# Model feature audit

**Verified locally on 2026-12-31.** The December 30 SPY daily candidate reproduced its archived probability of 0.5493871471765223 within 1e−12. The published historical prior was 0.5373754152823921. That is a difference of +1.20117 percentage points. Neither probability measures realized accuracy.

## Reproduction

The frozen artifact for `logistic_price_rsi_breakout_flag_v1` contains a StandardScaler and a logistic model. The review used the original NexusTrade snapshot named by the issue, restricted to complete NYSE SPY sessions available by the recorded cutoff. It checked artifact and source hashes using the existing loader and compared the recomputed final OHLCV and feature fingerprint to the issue. No model fit or provider query was required.

For feature j, z = (raw − training mean) / training scale. Its additive effect equals z × coefficient in log odds. The direct calculation and model pipeline agreed with the stored standardized inputs, contributions and final probability.

| December 30 component | Value |
| --- | ---: |
| Intercept | +0.1463495078951319 |
| Sum of 14 effects | +0.0518453198118191 |
| Log odds | +0.1981948277069510 |
| Logistic probability | 0.5493871471765223 |
| Additional calibration adjustment | 0 |
| Displayed probability | 54.94% |

The input closed December 29 at 16:00 ET. The artifact froze at 19:48:55 ET and registration followed at 19:49:03 ET. Issuance was December 30 at 09:23:41 ET. The model needs a completed input session after its freeze, so this forecast remains excluded despite arriving before the target opened. The December 31 daily forecast also matched its source, artifacts and recorded probability. This second input passed the chronology gate. Its outcome had not matured at review time.

## Inputs and context

| Active inputs | Meaning |
| --- | --- |
| ret_1, ret_5, ret_20 | One-, five- and twenty-session fractional close returns |
| intraday_ret, overnight_gap, range_pct | Close / open − 1, open / previous close − 1 and (high − low) / open |
| vol_10, vol_20 | Rolling standard deviations of one-session returns |
| ma_gap_10, ma_gap_50 | Close divided by trailing arithmetic mean minus one |
| volume_ratio_20 | Volume divided by trailing 20-session mean |
| technical_rsi_14 | Daily 14-period RSI |
| pattern_range_breakout, pattern_bull_flag | Confirmed binary pattern features from the training pipeline |

The largest positive December 30 contributions were the 10-session mean gap (+0.06907) and 20-session volatility (+0.06735). The largest negative effects were relative volume (−0.09067) and 10-session volatility (−0.05987). Both binary pattern inputs were zero. Their positive contributions reflect the fitted coefficients and centering around nonzero training means. A positive contribution alone does not establish pattern detection.

All fourteen features were present. The previous ten-row magnitude limit in `monitor_dashboard.py` omitted RSI, intraday return, bull flag and five-session return from this display. Feature Intelligence shows the full ordered list. Exact linear effects are available, so an approximate SHAP fit adds no information to this decomposition.

The feature list was fixed in `src/shadow.py`. There is no record of a selection test rejecting other predictors for this version. Daily regimes are stored context. Other technical indicators and pattern detections, options activity, implied volatility and cross-market relationships do not enter this formula. Separate research archives have reduced and uneven coverage. The historical options archive lacks verified publication times and complete open interest. No such historical series is substituted into an issue.

The five-minute model uses a separate scalar, 100 × log(current completed bar close / first completed bar close) divided by the square root of max(minutes left, 5) / 390. Its frozen coefficient and intercept already incorporate training standardization. Its target compares the session close with the regular open. The stored five-minute forecasts have no matched prior probability or regime labels. The new view leaves those fields unavailable. It checks model identity, prefix and receipt timing. A paper abstention does not invalidate an otherwise verified forecast.

## Scope and checks

`src.tv_ml.records(root, as_of=...)` gates issue visibility, target maturity, outcome ID and availability. Legacy priors lacking an ID get a stable version-and-date identifier. Daily abstention attempts use the recorded cutoff and distinct IDs. A later issue can coexist with a prior failed attempt. For historical replay only read the explanatory calculation on a visible record. `src.tv_ml.reconstruct(root, record)` rechecks the inputs and probability. Keep the original trusted artifacts and snapshots locally.

Eligible settled issues are analyzed separately by cohort and horizon. Version comparisons intersect dates and issue slots. Each session has equal weight regardless of issue count. The confusion matrix displays issue counts. Accuracy intervals resample 21-session daily or five-session intraday blocks and require at least two blocks. One settled intraday session cannot support such an interval or a two-class ROC. The intraday benchmark uses the first bar open and is a diagnostic. No training, simulated or reconstructed observations enter prospective scores. The prior and candidate comparison on December 30 is descriptive only.

Six offline tests passed with `python -m unittest discover -s tests -p test_tv_ml.py`. They cover late labels, invalid receipts, duplicate identities, independent standardized and calibrated probabilities, corrupt artifacts, matched cohorts and one-class display. Streamlit AppTest also rendered the installed archive in both forecast and feature scopes and all four evaluation cohorts. Browser integration is verified separately by the lead.
