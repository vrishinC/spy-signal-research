"""Nested chronological optimization with cross-fitted sigmoid calibration.

Runs offline on authorized cached inputs. All predictions, tuning decisions,
preprocessing fits and calibration fits are audited against label availability.
"""
import argparse
import hashlib
import importlib.metadata
import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import yaml
from lightgbm import LGBMClassifier
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from direction_model import paired_log_loss_interval, probability
from .data_loader import snapshot
from .evaluate import evaluate
from .feature_engineering import build

DEFAULTS = dict(outer_splits=5, outer_test_rows=126, inner_splits=3,
                inner_test_rows=63, calibration_rows=84, calibration_folds=3,
                refit_rows=21, min_base_rows=100, bootstrap_draws=2000,
                logistic_C=[.01, .1, 1.], boosting_depths=[1, 2, 3],
                boosting_trees=80, boosting_learning_rate=.03,
                boosting_min_child=40, boosting_reg_lambda=10., sigmoid_slope_l2=1.)
INPUT_GROUPS = {'price': 'A_baseline', 'price_options': 'G_price_options'}
METHODS = ('raw', 'sigmoid')


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False, default=str)+'\n')


def settings(config):
    unknown = set(config.get('optimization', {}))-set(DEFAULTS)
    if unknown: raise ValueError(f'Unknown optimization settings: {sorted(unknown)}')
    result = {**DEFAULTS, **config.get('optimization', {})}
    for name in ('outer_splits', 'outer_test_rows', 'inner_splits', 'inner_test_rows',
                 'calibration_rows', 'calibration_folds', 'refit_rows', 'min_base_rows',
                 'bootstrap_draws', 'boosting_trees', 'boosting_min_child'):
        value = result[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f'{name} must be a positive integer')
    if min(result['inner_splits'], result['outer_splits'], result['calibration_folds']) < 2:
        raise ValueError('At least two inner, outer and calibration folds required')
    if result['outer_splits'] * result['outer_test_rows'] < 21:
        raise ValueError('At least 21 outer predictions required for block uncertainty')
    if result['calibration_rows'] < result['calibration_folds']:
        raise ValueError('Too few calibration rows')
    for key in ('boosting_learning_rate', 'boosting_reg_lambda', 'sigmoid_slope_l2'):
        if not np.isfinite(result[key]) or result[key] <= 0:
            raise ValueError(f'{key} must be positive and finite')
    if not result['logistic_C'] or not result['boosting_depths']:
        raise ValueError('Both model search grids are required')
    if any(not np.isfinite(c) or c <= 0 for c in result['logistic_C']):
        raise ValueError('Logistic C values must be positive and finite')
    if any(isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= 3
           for d in result['boosting_depths']):
        raise ValueError('Shallow boosting depths must be 1, 2 or 3')
    if (len(result['logistic_C']) + len(result['boosting_depths'])) * 2 > 20:
        raise ValueError('Search budget is capped at 20 base parameter/input specifications')
    return result


def candidates(opts):
    result = []
    for family, parameter, values in [('logistic', 'C', opts['logistic_C']),
                                      ('boosting', 'depth', opts['boosting_depths'])]:
        for input_name in INPUT_GROUPS:
            for value in values:
                result.append(dict(family=family, input=input_name, parameter=parameter,
                                   value=value, id=f'{family}_{input_name}_{parameter}{value}'))
    return result


def estimator(spec, opts, seed):
    imputer = SimpleImputer(strategy='median', keep_empty_features=True)
    if spec['family'] == 'logistic':
        penalty = ({'alpha': 1 / spec['value']}
                   if 'alpha' in inspect.signature(LogisticRegression).parameters
                   else {'C': spec['value']})
        return make_pipeline(imputer, StandardScaler(),
                             LogisticRegression(**penalty, max_iter=2000, random_state=seed))
    depth = int(spec['value'])
    return make_pipeline(imputer, LGBMClassifier(
        n_estimators=opts['boosting_trees'], max_depth=depth, num_leaves=2**depth,
        min_child_samples=opts['boosting_min_child'], learning_rate=opts['boosting_learning_rate'],
        reg_lambda=opts['boosting_reg_lambda'], n_jobs=1, random_state=seed,
        verbosity=-1, deterministic=True, force_col_wise=True))


def check_frame(frame):
    if (frame.empty or not frame.index.is_unique or not frame.index.is_monotonic_increasing
            or frame.index.hasnans):
        raise ValueError('A nonempty unique chronological feature index is required')
    if frame[['target', 'target_date']].isna().any().any() or not frame.target.isin([0, 1]).all():
        raise ValueError('Complete binary labels and target dates are required')
    if not (pd.DatetimeIndex(frame.target_date) > frame.index).all():
        raise ValueError('Each target must follow its feature session')


def audit_fit(train, test, audit, context, role):
    if train.empty:
        raise ValueError('Empty training window')
    if test is not None and train.target_date.max() >= test.index[0]:
        raise ValueError('Training labels overlap the prediction window')
    audit.append({**context, 'role': role, 'fit_start': str(train.index[0]),
                  'fit_end': str(train.index[-1]), 'fit_target_end': str(train.target_date.max()),
                  'predict_start': str(test.index[0]) if test is not None else None,
                  'predict_end': str(test.index[-1]) if test is not None else None,
                  'fit_rows': len(train), 'predict_rows': len(test) if test is not None else 0})


def fit_base(train, test, cols, spec, opts, seed, audit, context, role):
    if len(train) < opts['min_base_rows']:
        raise ValueError('Insufficient base-model training rows for the declared calibration design')
    audit_fit(train, test, audit, context, role)
    if train.target.nunique() < 2:
        return dict(estimator=None, constant=float(np.clip(train.target.mean(), 1e-6, 1-1e-6)),
                    features=list(cols), sigmoid=None, single_class_fallback=True)
    model = estimator(spec, opts, seed).fit(train[cols], train.target.astype(int))
    return dict(estimator=model, features=list(cols), sigmoid=None, single_class_fallback=False)


def predict_bundle(bundle, frame):
    if bundle.get('estimator') is None:
        raw = np.full(len(frame), bundle['constant'])
    else:
        raw = probability(bundle['estimator'], frame[bundle['features']])
    raw = np.clip(raw, 1e-6, 1-1e-6)
    calibration = bundle.get('sigmoid')
    if calibration is not None:
        raw = expit(calibration['slope'] * logit(raw) + calibration['intercept'])
    return np.clip(raw, 1e-6, 1-1e-6)


def fit_sigmoid(raw, y, slope_l2=1.):
    """Regularized nondecreasing Platt-style map; zero slope is a prior forecast."""
    raw = np.asarray(raw, dtype=float); y = np.asarray(y, dtype=float)
    if not np.isfinite(slope_l2) or slope_l2 <= 0:
        raise ValueError('Positive finite sigmoid regularization required')
    if (raw.ndim != 1 or y.ndim != 1 or len(raw) != len(y) or len(y) < 2 or not np.isfinite(raw).all()
            or not np.isfinite(y).all() or not np.isin(y, [0, 1]).all()
            or ((raw < 0) | (raw > 1)).any()):
        raise ValueError('Finite aligned binary calibration observations required')
    x = logit(np.clip(raw, 1e-6, 1-1e-6))
    if len(np.unique(y)) < 2:
        prior = (y.sum()+.5)/(len(y)+1)
        return dict(slope=0., intercept=float(logit(prior)), rows=len(y), status='single_class_prior')
    n = len(y)
    def objective(ab):
        z = ab[0]*x + ab[1]; error = expit(z)-y
        loss = np.mean(np.logaddexp(0, z)-y*z) + .5*slope_l2*ab[0]**2/n
        gradient = np.array([np.mean(error*x)+slope_l2*ab[0]/n, np.mean(error)])
        return loss, gradient
    initial = [1., float(logit(y.mean())-x.mean())]
    fitted = minimize(objective, initial, jac=True, method='L-BFGS-B',
                      bounds=[(0., None), (None, None)], options={'ftol': 1e-12, 'gtol': 1e-8})
    if not fitted.success or not np.isfinite(fitted.x).all():
        raise ValueError('Sigmoid calibration failed to converge')
    return dict(slope=float(fitted.x[0]), intercept=float(fitted.x[1]), rows=n, status='fitted')


def fit_variants(train, test, cols, spec, opts, seed, audit, context):
    """Calibrate on strictly chronological OOF predictions, then refit on all past labels."""
    n = len(train); start = n-opts['calibration_rows']
    if start-1 < opts['min_base_rows']:
        raise ValueError('Insufficient history for chronological calibration')
    predictions = []; outcomes = []
    for fold, positions in enumerate(np.array_split(np.arange(start, n), opts['calibration_folds'])):
        cal = train.iloc[positions]
        history = train.iloc[:int(positions[0])-1]  # one-observation purge
        bundle = fit_base(history, cal, cols, spec, opts, seed, audit,
                          {**context, 'calibration_fold': fold}, 'calibration_oof_base')
        predictions.extend(predict_bundle(bundle, cal)); outcomes.extend(cal.target)
    cal_rows = train.iloc[start:]
    audit_fit(cal_rows, test, audit, context, 'sigmoid_from_chronological_oof')
    sigmoid = fit_sigmoid(predictions, outcomes, opts['sigmoid_slope_l2'])
    audit[-1].update(sigmoid_slope=sigmoid['slope'], sigmoid_intercept=sigmoid['intercept'],
                     sigmoid_status=sigmoid['status'])
    full = fit_base(train, test, cols, spec, opts, seed, audit, context, 'full_past_base_refit')
    return {'raw': full, 'sigmoid': {**full, 'sigmoid': sigmoid}}


def prior_bundle(train, rows=None):
    if rows is not None: train = train.iloc[-rows:]
    return dict(estimator=None, constant=float(np.clip(train.target.mean(), 1e-6, 1-1e-6)),
                features=[], sigmoid=None)


def validation_predictions(frame, positions, spec, cols, opts, seed, audit, context, prior_rows=None):
    result = {method: [] for method in METHODS}
    for offset in range(0, len(positions), opts['refit_rows']):
        block = positions[offset:offset+opts['refit_rows']]
        test = frame.iloc[block]; train = frame.iloc[:int(block[0])-1]
        if spec is None:
            prior_history = train if prior_rows is None else train.iloc[-prior_rows:]
            audit_fit(prior_history, test, audit, context, 'historical_prior')
            values = predict_bundle(prior_bundle(prior_history), test)
            for method in METHODS: result[method].extend(values)
        else:
            bundles = fit_variants(train, test, cols, spec, opts, seed, audit, context)
            for method in METHODS: result[method].extend(predict_bundle(bundles[method], test))
    return {k: np.asarray(v) for k, v in result.items()}


def tune(history, groups, opts, seed, audit, scores, context):
    """Every selection uses inner validation contained entirely in this history."""
    splits = list(TimeSeriesSplit(n_splits=opts['inner_splits'],
                  test_size=opts['inner_test_rows'], gap=1).split(history))
    choices = {}
    for arm, prior_rows in [('prior', None), ('prior_recent', opts['calibration_rows'])]:
        prior_losses = []
        for inner, (_, positions) in enumerate(splits):
            pred = validation_predictions(history, positions, None, [], opts, seed, audit,
                         {**context, 'inner_fold': inner, 'candidate': arm}, prior_rows)['raw']
            loss = float(log_loss(history.target.iloc[positions], pred, labels=[0, 1]))
            prior_losses.append(loss)
            scores.append({**context, 'inner_fold': inner, 'arm': arm, 'candidate': arm, 'log_loss': loss})
        choices[arm] = dict(spec=None, method='raw', prior_rows=prior_rows,
                            inner_log_loss=float(np.mean(prior_losses)))
    for spec in candidates(opts):
        losses = {method: [] for method in METHODS}
        cols = groups[INPUT_GROUPS[spec['input']]]
        for inner, (_, positions) in enumerate(splits):
            predictions = validation_predictions(history, positions, spec, cols, opts, seed, audit,
                           {**context, 'inner_fold': inner, 'candidate': spec['id']})
            for method in METHODS:
                loss = float(log_loss(history.target.iloc[positions], predictions[method], labels=[0, 1]))
                losses[method].append(loss)
                arm = f"{spec['family']}_{spec['input']}_{method}"
                scores.append({**context, 'inner_fold': inner, 'arm': arm,
                               'candidate': spec['id'], 'log_loss': loss})
        for method in METHODS:
            arm = f"{spec['family']}_{spec['input']}_{method}"
            score = float(np.mean(losses[method]))
            if arm not in choices or score < choices[arm]['inner_log_loss'] - 1e-12:
                choices[arm] = dict(spec=spec, method=method, inner_log_loss=score)
    best_loss = min(choice['inner_log_loss'] for choice in choices.values())
    winner = next(arm for arm, choice in choices.items()
                  if choice['inner_log_loss'] <= best_loss + 1e-12)
    return choices, winner


def nested_walk_forward(frame, groups, opts, seed=42, freeze=None):
    check_frame(frame)
    for key in INPUT_GROUPS.values():
        if key not in groups: raise ValueError(f'Missing required input group: {key}')
    audit = []; scores = []; selections = []; pieces = []
    splits = TimeSeriesSplit(n_splits=opts['outer_splits'], test_size=opts['outer_test_rows'], gap=1)
    for outer, (train_positions, positions) in enumerate(splits.split(frame), 1):
        history = frame.iloc[train_positions]
        audit_fit(history, frame.iloc[positions], audit, {'stage': 'outer_selection', 'outer_fold': outer},
                  'inner_search_history')
        print(f'Outer fold {outer}/{opts["outer_splits"]}: tuning on {len(history)} earlier rows', flush=True)
        choices, winner = tune(history, groups, opts, seed, audit, scores,
                               {'stage': 'inner_search', 'outer_fold': outer})
        selection = dict(outer_fold=outer, train_end=str(history.index[-1]),
                         train_target_end=str(history.target_date.max()),
                         test_start=str(frame.index[positions[0]]), test_end=str(frame.index[positions[-1]]),
                         selected_arm=winner, choices=choices)
        if freeze is not None: freeze(outer, selection)  # BEFORE outer scoring
        selections.append(selection)
        predictions = frame.iloc[positions][['target', 'target_date', 'next_return']].copy()
        predictions['outer_fold'] = outer
        for offset in range(0, len(positions), opts['refit_rows']):
            block = positions[offset:offset+opts['refit_rows']]
            test = frame.iloc[block]; past = frame.iloc[:int(block[0])-1]
            cache = {}
            audit_fit(past, test, audit, {'stage': 'outer_prediction', 'outer_fold': outer}, 'historical_prior')
            predictions.loc[test.index, 'prior'] = predict_bundle(prior_bundle(past), test)
            recent = past.iloc[-opts['calibration_rows']:]
            audit_fit(recent, test, audit, {'stage': 'outer_prediction', 'outer_fold': outer}, 'historical_prior_recent')
            predictions.loc[test.index, 'prior_recent'] = predict_bundle(prior_bundle(recent), test)
            for arm, choice in choices.items():
                if choice['spec'] is None: continue
                spec = choice['spec']; key = spec['id']
                if key not in cache:
                    cols = groups[INPUT_GROUPS[spec['input']]]
                    cache[key] = fit_variants(past, test, cols, spec, opts, seed, audit,
                                {'stage': 'outer_prediction', 'outer_fold': outer, 'candidate': key})
                predictions.loc[test.index, arm] = predict_bundle(cache[key][choice['method']], test)
        predictions['nested_selector'] = predictions[winner]
        pieces.append(predictions)
        print(f'Outer fold {outer}: froze {winner}; generated {len(predictions)} forward predictions', flush=True)
    return pd.concat(pieces), selections, audit, scores


def probability_metrics(y, prob):
    y = np.asarray(y); prob = np.asarray(prob)
    result = evaluate(y, prob)
    observed = []; forecast = []; counts = []; ece = 0.
    for group in range(5):
        mask = np.minimum((prob*5).astype(int), 4) == group
        if mask.any():
            a = float(y[mask].mean()); b = float(prob[mask].mean()); n = int(mask.sum())
            observed.append(a); forecast.append(b); counts.append(n); ece += n/len(y)*abs(a-b)
    result['calibration'] = dict(mean_forecast=forecast, observed_frequency=observed, counts=counts)
    result.update(mean_probability=float(prob.mean()), observed_up_rate=float(y.mean()),
                  ece_5_bins=float(ece))
    return result


def run(config, prices, chain, out):
    opts = settings(config); config = dict(config)
    if not config.get('exchange_calendar'): raise ValueError('Exchange-calendar validation is required')
    if config.get('target', 'open_to_close') != 'open_to_close':
        raise ValueError('This experiment is fixed to next-session open-to-close direction')
    if not chain: raise ValueError('The matched experiment requires authorized options inputs')
    out = Path(out)
    if out.exists(): raise FileExistsError('Choose a fresh experiment directory')
    all_features, groups, p = build(prices, chain, config=config)
    frame = all_features.dropna(subset=['target', 'target_date', 'next_return'])
    check_frame(frame)
    out.mkdir(parents=True)
    code_root = Path(__file__).resolve().parents[1]
    plan = dict(experiment_type='nested_optimization', created_before_fitting_at_utc=datetime.now(timezone.utc).isoformat(),
                evaluation_status='Retrospective: all source periods, including 2026, have already been inspected',
                primary='Nested inner-selected policy minus expanding historical-prior outer log loss',
                controls='Expanding empirical prior and recent calibration_rows empirical prior; both eligible for selection',
                secondary='Family/input/calibration comparisons; descriptive without multiplicity correction',
                config=config, optimization=opts, candidates=candidates(opts),
                calibration='Nonnegative-slope regularized sigmoid on purged forward OOF predictions from the most recent calibration_rows; base then refit on all past labels',
                update_policy='Parameters/method/selector frozen per outer fold; weights and calibrators refit on available past labels every refit_rows',
                future_policy='Final choice uses full-history inner scores only; pooled outer ranking is not used to select the future model',
                feature_groups={k: groups[k] for k in INPUT_GROUPS.values()}, matched_rows=len(frame),
                input_sha256={k: hashlib.sha256(Path(v).read_bytes()).hexdigest() for k, v in [('prices', prices), ('chain', chain)]},
                source_code_sha256={name: hashlib.sha256((code_root/name).read_bytes()).hexdigest() for name in ['src/optimize.py', 'src/feature_engineering.py', 'src/options_features.py', 'direction_model.py']},
                package_versions={name: importlib.metadata.version(name) for name in ['numpy', 'pandas', 'scikit-learn', 'scipy', 'lightgbm']},
                source_limitations='Reduced contract subset; Greek publication timing and historical vintages not verified; options lagged one complete underlying session')
    write_json(out/'study_plan.json', plan)
    snapshot(p, prices, out/'prices.parquet', 'OHLCV', config.get('symbol', 'SPY'))
    all_features.to_parquet(out/'features.parquet')
    def freeze(outer, selection): write_json(out/f'frozen_outer_fold_{outer:02d}.json', selection)
    predictions, selections, audit, scores = nested_walk_forward(frame, groups, opts, config.get('seed', 42), freeze)
    # Make the future choice without consulting pooled outer metrics or their ranking.
    final_choices, final_winner = tune(frame, groups, opts, config.get('seed', 42), audit, scores,
                                      {'stage': 'future_selection', 'outer_fold': 0})
    chosen = final_choices[final_winner]
    if chosen['spec'] is None:
        future_model = prior_bundle(frame, chosen.get('prior_rows'))
    else:
        cols = groups[INPUT_GROUPS[chosen['spec']['input']]]
        future_model = fit_variants(frame, None, cols, chosen['spec'], opts, config.get('seed', 42),
                                   audit, {'stage': 'future_fit', 'outer_fold': 0})[chosen['method']]
    future = dict(frozen_at_utc=datetime.now(timezone.utc).isoformat(), selected_arm=final_winner,
                  choice=chosen, all_inner_choices=final_choices,
                  selection_basis='Final purged inner walk-forward scores on all available history; no pooled outer ranking',
                  training_feature_end=str(frame.index[-1]), training_label_end=str(frame.target_date.max()),
                  requires_new_data_after_freeze=True, stale_input_forecast_emitted=False,
                  features=future_model['features'], calibration=future_model.get('sigmoid'))
    write_json(out/'frozen_future_specification.json', future)
    joblib.dump({'probability_model': future_model, 'specification': future, 'config': config}, out/'future_model.joblib')
    arms = [c for c in predictions if c not in ['target', 'target_date', 'next_return', 'outer_fold']]
    metrics = dict(experiment_type='nested_optimization', dataset='retrospective_real_historical',
                   evaluation_status=plan['evaluation_status'], rows=len(frame), outer_rows=len(predictions),
                   outer_folds=opts['outer_splits'], selected_future_arm=final_winner, groups={})
    fold_metrics = []
    for arm in arms:
        family = 'prior' if arm == 'prior' else 'inner_selected_policy' if arm == 'nested_selector' else arm.split('_')[0]
        metrics['groups'][arm] = {'model': family, **probability_metrics(predictions.target, predictions[arm])}
        for fold, part in predictions.groupby('outer_fold'):
            fold_metrics.append(dict(outer_fold=int(fold), arm=arm, rows=len(part),
                                     **probability_metrics(part.target, part[arm])))
    compare = lambda reference, candidate: paired_log_loss_interval(predictions.target, predictions[reference], predictions[candidate], draws=opts['bootstrap_draws'])
    metrics['vs_prior'] = {arm: compare('prior', arm) for arm in arms if arm != 'prior'}
    metrics['primary'] = metrics['vs_prior']['nested_selector']
    metrics['calibrated_options_minus_price'] = {
        family: compare(f'{family}_price_sigmoid', f'{family}_price_options_sigmoid') for family in ['logistic', 'boosting']}
    metrics['sigmoid_minus_raw'] = {
        f'{family}_{input_name}': compare(f'{family}_{input_name}_raw', f'{family}_{input_name}_sigmoid')
        for family in ['logistic', 'boosting'] for input_name in INPUT_GROUPS}
    predictions.to_csv(out/'outer_predictions.csv', index_label='feature_date')
    pd.DataFrame(scores).to_csv(out/'inner_scores.csv', index=False)
    pd.DataFrame(audit).to_csv(out/'fit_audit.csv', index=False)
    pd.DataFrame(fold_metrics).to_csv(out/'outer_fold_metrics.csv', index=False)
    write_json(out/'outer_selections.json', selections)
    write_json(out/'metrics.json', metrics)
    write_report(out, metrics, future, plan, selections)
    print(json.dumps({'status': 'completed', 'outer_rows': len(predictions), 'primary': metrics['primary'],
                      'frozen_future_arm': final_winner, 'output': str(out)}, indent=2), flush=True)
    return metrics


def write_report(out, metrics, future, plan, selections):
    primary = metrics['primary']
    lines = ['# Nested SPY optimization experiment', '',
             '**Retrospective evaluation:** these source periods were inspected in earlier research. Nested chronology prevents per-prediction leakage, but this is not a new untouched test.', '',
             f"{metrics['rows']} matched labeled observations; {metrics['outer_rows']} forward predictions across {metrics['outer_folds']} expanding outer windows.", '',
             '## Comparison', '',
             '| Arm | Log loss | Brier | ROC-AUC | Accuracy |',
             '|---|---:|---:|---:|---:|']
    for arm, result in metrics['groups'].items():
        auc = f"{result['roc_auc']:.4f}" if result['roc_auc'] is not None else 'n/a'
        lines.append(f"| {arm} | {result['log_loss']:.6f} | {result['brier']:.6f} | {auc} | {result['accuracy']:.2%} |")
    lines += ['', f"Primary inner-selected-policy minus prior log-loss difference: {primary['mean']:+.6f}; descriptive paired 95% interval [{primary['ci95'][0]:+.6f}, {primary['ci95'][1]:+.6f}]. Negative favors the policy.", '',
              'Secondary family/input/calibration comparisons are descriptive and are saved in metrics.json. Intervals use 21-observation moving blocks and do not correct for repeated research or all model/data choices.', '',
              '## Chronology and calibration', '',
              'Every outer window freezes parameters, calibration method and its selected policy using inner forward validation on earlier labels only. Within validation and outer windows, model weights and calibrators update every declared refit interval using revealed past labels. A one-observation purge and explicit target-date checks apply at every predictive fit.', '',
              'The sigmoid uses nonnegative slope and L2 slope regularization. It is fitted to forward out-of-fold predictions over the most recent calibration window. Base models for those predictions see only earlier labels. The final base model is then refit on all available past labels, with preprocessing refit inside every model fit. A zero sigmoid slope produces a recent-prior probability; calibration does not establish new ranking information.', '',
              'Raw and sigmoid arms each tune their parameters independently, so their contrast compares tuned policies rather than the isolated transformation of one fixed model. Both input groups use identical eligible rows. Expanding and recent-calibration-window priors are eligible for the inner-selected policy; the recent prior controls for base-rate tracking.', '',
              'Full score histories, frozen fold specifications, fit/target/prediction dates and sigmoid coefficients are saved in inner_scores.csv, frozen_outer_fold_*.json and fit_audit.csv.', '',
              '## Choice for prospective testing', '',
              f"Frozen arm: **{future['selected_arm']}**. Selection uses a separate final inner search on all available history, not the pooled outer ranking. The fit uses labels through {future['training_label_end']} and was frozen at {future['frozen_at_utc']}.", '',
              'future_model.joblib contains the fitted model and calibrator. Fresh testing requires newly completed-session inputs and predictions logged after the freeze. No forecast is emitted on stale saved inputs.', '',
              '## Limits', '', plan['source_limitations']+'.', '',
              'Only probability forecasting is optimized here; trading thresholds and P&L are not optimized. The original study artifacts remain unchanged. Models showing better retrospective scores still require prospective validation.', '']
    (out/'report.md').write_text('\n'.join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True); parser.add_argument('--prices', required=True)
    parser.add_argument('--chain', required=True); parser.add_argument('--out', required=True)
    args = parser.parse_args()
    run(yaml.safe_load(Path(args.config).read_text()), args.prices, args.chain, args.out)


if __name__ == '__main__':
    main()
