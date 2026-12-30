# Requirement traceability

| Requirement | Owner | Implementation | Test evidence | Status | Remaining limitation |
| --- | --- | --- | --- | --- | --- |
| Audit and preserve baseline | A0 | reports/INITIAL_REPOSITORY_AUDIT.md | Clean efc9a67, 89 tests in 32.888 s | COMPLETED | Separate installation retained |
| Seven agents and state | A0 | AGENTS.md, .codex/agents, docs/AGENT_RESPONSIBILITIES.md | Seven separate handoffs, role TOML parsed | COMPLETED | Future automatic discovery unverified |
| MCP and price book | A1 | src/providers, src/data_reconciliation.py | 14 allowlisted schemas, two authenticated providers, offline denial and book tests | PARTIALLY COMPLETED | Session attribution and seven historical failures unresolved |
| Data and context coverage | A1 | src/providers/context.py, index_history.py | 18 instruments, 497 VIX closes, revision and interpolation tests | PARTIALLY COMPLETED | Missing macro vintages and direct factors |
| Flag correction and indicators | A2 | src/chart_patterns.py, technical_indicators.py | Both signs reproduced, prefix and suffix perturbations at seven windows | COMPLETED | Non-daily aggregation verified on synthetic inputs |
| Chart evidence | A2 | src/pattern_research.py | 117 comparisons, 68 eligible, multiplicity correction | COMPLETED | Daily evidence only |
| Strike basis and corporate actions | A3 | direction_model.py | 9 targeted tests, 9,646 contract observations | COMPLETED | Nonstandard deliverables rejected, underlying history incomplete |
| Volatility, liquidity and tenor | A3 | src/options_surface.py | 27 historical comparisons, synthetic OI tests | PARTIALLY COMPLETED | No 0–7 DTE or historical OI |
| Shared inference and missing inputs | A0 | src/inference.py, feature_engineering.py, live.py | Training parity, labels excluded, late and partial chains rejected | COMPLETED | Live timed chain not supplied |
| Daily A and B and ablations | A4 | src/candidates.py | 630 matched target sessions per horizon, 5 regression checks | COMPLETED | Retrospective only |
| Forward correlations and stability | A4 | src/correlation_study.py | 22 relationships, six windows, Holm tests | COMPLETED | Unavailable inputs excluded |
| Intraday C and D benchmarks | A5 | src/validation.py | Independent reconstruction of 100 sessions, 25 validation | COMPLETED | C evaluated historically only |
| Independent validation | A5 | reports/MODEL_VALIDATION_REPORT.md | 4,433 archived windows, paired metrics, bootstrap intervals, accounting checks | COMPLETED | Daily estimator training not independently refit |
| Simulation and risk | A6 | src/paper.py, paper_replay.py | 78 ticks, 23 fills, 6 balances, 8 tests | PARTIALLY COMPLETED | Options and combined signals unavailable |
| Dashboard and local notifications | A7 | dashboard.py, src/monitor_dashboard.py, monitor_alerts.py | 15 Streamlit pages and 5 tests | PARTIALLY COMPLETED | Separate installed app unchanged, manual accessibility unverified |
| Lockfile and CI | A0 | requirements-lock.txt, pyproject.toml, .github/workflows/verification.yml | 74 pins, pip check, Ruff, focused mypy, synthetic demo | PARTIALLY COMPLETED | Remote CI and dependency review not run |
| Experiment identity, selection and rollback | A0 | src/experiments.py, shadow.py | Two retained fits, selected ID, hashes verified and tampering test passed | PARTIALLY COMPLETED | Lifecycle approvals remain manual |
| Operational scheduling | A0 | src/operations.py, session_signals.py | Calendar fixtures, real abstention, lock, stop and restart | PARTIALLY COMPLETED | No full live session yet |
| Login service startup | A0 | scripts/shadow_agent.py | Valid plist, stalled before interpreter initialization, job unloaded | FAILED | Foreground worker verified instead |
| Data continuity and backups | A0 | src/operations.py | Local journal backup, paper restart and reconstruction checks | PARTIALLY COMPLETED | Production restore drill outstanding |
| Historical reproduction | A0, A5 | reports/DATASET_MANIFEST.md, docs/INSTALLATION.md | 20 input digests, pipeline demo and archived score replication | COMPLETED | Exact replay requires licensed source files |
| Next daily issuance | A0, A1 | data/market_research/abstentions (private) | Two feeds lacked the completed SPY bar in the latest checked receipt | BLOCKED | Wait for validated daily input before target opens |
| Prospective assessment | A5 | docs/VALIDATION_PROTOCOL.md | Registration, missed-date denominator and eligibility controls | BLOCKED | 252 future sessions required |
| Profitability or promotion | A5, A6 | reports/RESEARCH_RESULTS.md | No significant incremental daily advantage, one paper day | NOT VERIFIED | Insufficient prospective and execution evidence |
