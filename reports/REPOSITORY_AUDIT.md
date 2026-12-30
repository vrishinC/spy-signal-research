# Repository audit

The original [inventory](EXISTING_SYSTEM_INVENTORY.md) and [baseline](BASELINE_TEST_RESULTS.md) describe a clean checkout at efc9a67. Development used feature/multi-agent-quant-system. Existing study archives, model JSON, TradingView files, installed applications and historical results were preserved. Local configuration and data remain outside Git.

| Finding | Reproduction and disposition |
| --- | --- |
| 1. Static daily output | Confirmed constant 0.5373754152823921 and empty features. Keep as a labeled benchmark. Separate shadow logistic artifact. |
| 2. Live feature restrictions | make_forecast previously rejected all features outside PRICE. Shared build_frame now supports chart and timed option transforms. Missing or malformed data pause inference. No historical chain was passed off as live. |
| 3. Flag leakage | A future-only perturbation flipped bull and bear flags at lookbacks 10 and 15. Enforce a 20-session pole history. Seven-window prefix and perturbation tests pass. |
| 4. Adjustments | Using adjusted 50 against raw strikes around 100 selected the wrong IV. Use unadjusted_close and check contract identity, basis and times. All matched archive prices agreed. |
| 5. Book warning | Live schema lacks session. Keep warning. Seven older generic failures cannot be disambiguated. |
| 6. Daily ML | Independent prior loss 0.693022 versus 0.695935 for the original selector. Additional 30 paired probability comparisons found no advantage. |
| 7. Intraday claims | Reproduced 75.05% on 25 sessions. Observed sign reached 83.02%. See independent report for target C. |
| 8. Reproducibility | Locked dependencies, generator fixtures, input fingerprints, experiment IDs, fit logs and commands. Private inputs required for exact historical reproduction. |
| 9. Simulation | Added local six-portfolio ledger alongside original daily simulator. Confirmed 78 ticks and 23 fills on a proxy replay. |
| 10. Coverage | Original 89 passed. Integrated 137 passed. CI added and evaluated locally only. |

## Engineering review

The original price-only path, training feature groups and research explanation path could disagree. New candidate inference reuses the training transforms, checks the last date and rejects label names. Generic legacy training, the nested optimizer and the newer matched study still serve different experiments. Existing external copies are operationally separate. Preserve those boundaries until a deliberate service migration.

Provider allowlists, cached calls, bounded retries, snapshot checksums and chronological joins reduce redundant work. The original close collector still fetches a large overlapping history. Pattern scans and full historical evaluation remain batch operations. The observer polls on a five-minute cadence without fitting models. Source paths and feature defaults are explicit in configs, entry points and the registry. Filesystem locks and process control target POSIX. Serialized models require trusted local provenance.

The clean environment passed import-driven tests, package consistency, targeted type checks and repository-wide syntax and undefined-name lint. No exhaustive proof of dead-code absence, circular import freedom, dependency necessity, remote security posture or performance under sustained load is claimed. Historical scripts and notebooks remain for reproducibility.
