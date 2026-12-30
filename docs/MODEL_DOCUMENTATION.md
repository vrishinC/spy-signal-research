# Models and intended use

The published daily prior is 0.5373754152823921 for SPY closing above its next regular open. It has no market features. Historical tests use the prior available inside each fold. The published value would leak subsequent outcomes into earlier tests.

The separate shadow candidate standardizes 11 price and volume predictors plus RSI, range breakout and bull flag. It fits a fixed logistic regression once. Contributions are standardized values times coefficients in log-odds units. The observer records both a frozen and expanding reference when the full intervening history is present. Rolling updates beyond the available daily window can leave the expanding comparison unavailable. No options or cross-market model was promoted.

The intraday model uses log movement from the first completed five-minute close scaled by remaining time. It forecasts final direction against the regular open. A same-session remaining-return refit appears only in independent validation. Using Robinhood bars with a model trained on NexusTrade remains experimental.

See [daily comparisons](../reports/MODEL_COMPARISON.md) and [independent review](../reports/MODEL_VALIDATION_REPORT.md) for the benchmark failures, calibration and uncertainty.
