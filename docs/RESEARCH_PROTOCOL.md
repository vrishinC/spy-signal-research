# Research protocol

Ask whether a specified feature group adds predictive information to an expanding historical probability. Declare the horizon, predictors, available input dates, training rule and comparison family before inspecting performance. No archive in this study is an untouched holdout.

| Target | Decision | Positive outcome |
| --- | --- | --- |
| A | Before next open using completed daily data | Next close above next open |
| B | After current close | Next close above current close |
| C | After a completed intraday bar, before session end | Official close above sampled price |
| D | Same timestamp as C | Official close above official open |

A and B use a complete exchange calendar before lagging and matching. A match on complete cases can change the population. B includes a price observed before a possible fill. C and D use distinct labels and models. The first five-minute close supplies a feature anchor, never the official open label. C is an offline comparison. D is available in the shadow loop. Simulated decisions must wait for later eligible prices.

Use training-only transforms, purged chronological inner validation and matched outer dates. Do not choose features by the reported test scores. Options were delayed one session in the historical comparison. The archive does not prove publication at that time. Compare uncertainty at the session level. Preserve rejected trials and immutable first decisions. Follow [independent validation](VALIDATION_PROTOCOL.md) before considering any change of use.
