# Data contracts

| Field | Meaning |
| --- | --- |
| date | Timezone-naive NYSE session label, unique and ascending |
| open, high, low, close, volume | Consistent source OHLCV. Validate range, sign, finiteness and calendar before labels |
| unadjusted_close | As-traded SPY price for comparison with contract strikes |
| observed | Event timestamp with timezone. A bar start requires waiting the entire interval |
| published | Provider publication instant if supplied. Null indicates unknown |
| retrieved, ingested, available | Receipt, ingestion and earliest recorded use. Legacy records may have only receipt and availability |
| provider, symbol, session, precision, basis | Source and comparison keys. Unknown conventions block comparable-book inference |
| target_date | Session being predicted. Targets are built before matching source subsets |
| issued_at_utc, cutoff | Decision time and information cutoff |
| probability_up, probability_down_or_flat | Complementary probabilities. A tie belongs to the latter |
| prospective_eligible | Decision precedes the open and feature close follows model freeze for daily scoring |
| available, actual | Independent outcome receipt and binary realization |

A daily option input uses date, expiration, strike, type, bid, ask, volume, iv and delta. Live use additionally requires raw spot, one provider, observed at the session close and ordered published, retrieved and available timestamps by cutoff. Missing measurements retain unknown status. See [legacy field definitions](../reports/DATA_DICTIONARY.md), [technical definitions](FEATURE_DEFINITIONS.md) and [option research](../reports/OPTIONS_RESEARCH.md).
