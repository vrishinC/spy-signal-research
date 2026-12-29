# Nested optimization experiment

Run `python -m src.optimize` with the frozen `configs/spy_optimization_001.yaml`,
authorized cached prices and the historical reduced-chain CSV. Choose a fresh
output directory. The experiment reuses the matched date policy, 11 price features,
five IV/skew/term features and one complete-session options lag.

## Fixed search

- Expanding historical prior and an 84-observation recent-prior control.
- Logistic regression with C = .01, .1 or 1 (inverse regularization strength).
- LightGBM with depth 1, 2 or 3, 80 trees, learning rate .03, at least 40 child
  observations and L2 regularization 10.
- Each learned family uses price alone or price plus the same five lagged options
  features. Raw and sigmoid-calibrated variants tune their parameters separately.
- Twelve base parameter/input specifications; calibration adds two variants per
  specification. The selector can fall back to either prior. Numerically tied
  scores prefer the simpler, earlier-listed prior/parameter choice.

## Nested forward evaluation

Five expanding outer windows each predict 126 observations. Each window performs
three inner forward validation folds of 63 observations, contained entirely in its
past. Inner mean log loss selects the parameters for every family/input/calibration
arm, and also selects the policy used by `nested_selector`. Freeze files are written
before each outer window's predictions.

Within both inner validation and outer prediction windows, model weights and
calibrators update every 21 eligible observations using earlier revealed labels.
Parameters, calibration method and the selected arm stay frozen through the outer
window. This evaluates the same updating policy during tuning and scoring.

All predictive training boundaries purge one eligible observation and explicitly
require every training target date to precede the prediction window's first feature
date. Imputation and scaling are fitted independently inside each base fit.

## Calibration

For each fit, generate chronological out-of-fold predictions over the most recent
84 training observations, using three forward calibration blocks. Each block's
model sees only earlier labels, with the same purge. Fit a regularized sigmoid to
those predictions and labels, with a nonnegative slope. Then refit the base estimator
on all available past labels and apply the learned sigmoid to its predictions.
This refit pattern resembles cross-fitted calibration with a final full-data base
refit; calibration outcomes never include the upcoming validation/test block.

The sigmoid minimizes binary log loss with an L2 penalty on its slope. Nonnegative
slope prevents calibration from acting as a searched signal inversion; a zero slope
becomes a recent-prior estimate. The explicit recent-prior control helps distinguish
base-rate adaptation from added feature information. Single-class calibration
windows use a finite smoothed prior, recorded in the audit.

Raw versus calibrated comparisons evaluate separately tuned policies, not just a
transformation of a single fixed parameter choice. Calibration curves and bin counts
are reported alongside log loss, Brier score, AUC and accuracy. Log loss and Brier
score reflect discrimination as well as calibration.

## Primary endpoint and future freeze

The primary comparison is the inner-selected policy minus the expanding historical
prior in pooled outer log loss. Family, calibration and input comparisons are
secondary descriptive results. Paired uncertainty uses the existing 21-observation
moving-block bootstrap with 2,000 draws; it does not correct all research choices.

After the outer predictions are generated, a separate inner search on all available
history selects a candidate for future testing. It does not use the pooled outer
ranking. Save that selection and its fitted model before reporting pooled outer
scores. New completed-session inputs and predictions logged after the freeze are
required for prospective testing. No stale-input forecast is emitted.

## Artifacts and limitations

The run saves the plan and source/input hashes, every frozen outer selection,
all inner scores, every fit/label/prediction boundary, sigmoid coefficients, outer
predictions, per-fold and pooled metrics, confidence intervals, a portable future
model bundle, and a Markdown report. The Streamlit dashboard recognizes this run
format while preserving earlier experiment views.

The existing source history, including 2026, has already been inspected. Nested
chronology checks do not turn it into a new untouched test. Greek publication timing
and original-release vintages remain unverified. This is retrospective research
on a reduced contract subset. No trading threshold or P&L optimization is performed.

Method references:

- https://scikit-learn.org/stable/modules/calibration.html
- https://scikit-learn.org/stable/auto_examples/model_selection/plot_nested_cross_validation_iris.html
