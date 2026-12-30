# Architecture

```mermaid
flowchart LR
  MCP[Read-only market data] --> R[Timestamped receipts]
  R --> Q[Calendar and quality checks]
  A[Licensed archives] --> Q
  Q --> F[Shared feature functions]
  F --> H[Historical walk-forward studies]
  F --> S[Frozen shadow model]
  Q --> P[Static prior]
  Q --> I[Completed five-minute bars]
  I --> T[Intraday forecasts]
  I --> B[Local paper ledger]
  S --> J[First issuances and outcomes]
  T --> J
  P --> J
  J --> V[Independent scoring]
  H --> V
  B --> V
  V --> D[Streamlit and reports]
  R --> D
```

The original flat modules remain importable. Provider adapters handle discovery, schema checks, rate limits and read-only dispatch. The daily collector stores immutable snapshots and a replaceable latest view. The observer can mirror a separate installation's latest view and copy first-issued records without changing the source. Its own outputs live beneath data/market_research.

Historical studies call src.feature_engineering.build. Dynamic inference calls build_frame through src.inference with the saved configuration and a restricted feature list. Prices and target columns stay separate at prediction. A price-only model takes the same price_features path. Option-dependent candidates require an explicit timestamped EOD chain. Cross-market studies remain offline.

Training and registry writes run on demand. The worker reads a deliberately selected shadow ID, holds a process lock, stores immutable decisions, and appends separate results. PaperBook consumes local observations with no provider dependency. Validation reads the persisted evidence. No order transport exists in the ledger. Streamlit reads saved results, and its existing manual refresh may invoke the collector.
