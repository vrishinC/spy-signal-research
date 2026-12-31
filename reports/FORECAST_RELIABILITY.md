# Forecast reliability · December 30, 2026

The worker recorded **47 of 77 scheduled five-minute forecasts (61.04%)**. All 30 missing slots lacked a matching worker tick. There was no evidence of a rejected provider response for those slots. The separate paper simulation abstained on **15 of the 47** saved forecasts because their inputs arrived late.

## Interval audit

The NYSE session ran from 09:30 to 16:00 New York time. The first completed bar ended at 09:35. The 16:00 close resolves the prediction target and cannot generate another eligible forecast. Each slot has a five-minute processing window. The worker targeted 10 seconds after the bar ended. This is a local operational audit of the original records. No forecast was reconstructed or inserted.

| Evidence | Result |
| --- | --- |
| Saved records with valid forecast timestamps and probabilities | 47 |
| Scheduled slots with an intraday worker record or valid forecast | 47 |
| Recorded worker ticks for these slots | 50, including three repeat ticks |
| Failed intraday attempts or forecast-level abstentions in this log | 0 |
| Missed slots with the scheduled tick between recorded sleep and wake | 29 |
| Missed slot during a system restart window | 1 at 14:35 ET |
| Paper evaluation without a recorded abstention | 32, which does not imply 32 fills |
| Paper abstentions for delayed inputs | 15 |

The 29 missed bar times during sleep, grouped by hour in ET, were 09:35, 09:45, 09:50, 10:00, 10:05, 10:15, 10:20, 10:30, 10:35, 10:45, 11:05, 11:15, 11:20, 11:35, 11:40, 12:00, 12:05, 12:15, 12:20, 12:30, 12:35, 12:45, 12:50, 12:55, 13:05, 13:30, 13:45, 14:00 and 14:05. macOS power records bracket the targeted tick for each. Brief maintenance wakes explain why some other forecasts were saved during this period. Shutdown and reboot records show 14:31 ET, followed by a power service start at 14:41:44 and scheduler activity at 14:42:29. This brackets the 14:35 miss. These are observed overlaps, with no direct observation of what a provider would have returned while the worker was absent.

Separate categories for collector downtime, scheduler failure, missing data, invalid observations, provider outage, MCP disconnection, rate limiting and timestamp issues require positive evidence. A generic timeout or an absent record by itself leaves the cause unknown. The main daily collector is separate from the intraday endpoint.

## Why paper abstained

For every flagged forecast the last bar in its saved receipt had positive volume. The interval between bar end and feature cutoff was 123.033 to 287.472 seconds. The paper path in `src/session_signals.py` abstains above 120 seconds or below one unit of volume. The time condition alone explains all 15. Confidence, directional threshold and portfolio risk limits did not cause these skips. The saved research forecast is still distinct from a timely simulated decision.

## Why the daily forecast was excluded

The stored artifact digest matched the forecast and registry. The selected model was `logistic_price_rsi_breakout_flag_v1`. Its 54.94% estimate and the static prior's 53.74% describe the subsequent open-to-close direction. No improvement follows from this probability difference.

| Event | UTC |
| --- | --- |
| Last training label | 2026-12-23 session |
| Input session closed | 2026-12-29 21:00:00 |
| Candidate frozen | 2026-12-30 00:48:55.979043 |
| Candidate registered | 2026-12-30 00:49:03.166653 |
| Forecast cutoff | 2026-12-30 14:23:41.246718 |
| Forecast issued | 2026-12-30 14:23:41.826461 |
| Target opened | 2026-12-30 14:30:00 |

The candidate was issued before the target open. Its input session had already closed when the model was frozen. The protocol requires an input close after freeze, so the forecast remains ineligible. The earlier “Incomplete or ineligible observations” entries were two daily attempts for different versions at 00:46 and 00:49 UTC. Their shared snapshot expected December 29 but NexusTrade SPY bars ended December 28. This is a separate timing issue from the 15 paper decisions.

## Monitoring and limitations

`src/tv_reliability.timeline(root, day)` reads immutable intraday files, bar receipts, rotating operations logs and optional local power evidence. The dashboard displays each slot, UTC issuance, delay, tick count and paper disposition. The private audit retains a 77-row JSON timeline and sanitized sleep intervals under the ignored agent state. An installation without the power evidence shows unknown causes. No private timeline is required for public tests.

The availability target is at least 99% over elapsed scheduled windows. Processing measures slots with evidence of an attempt, an intentional abstention or a valid forecast divided by elapsed slots. Also report valid forecasts, failed attempts, unknown or missing executions, and paper abstentions separately. At 77 slots a single missed execution misses the daily target. A current unfinished slot remains outside the denominator.

The managed worker already has an idle sleep assertion and reboot checks. Idle sleep prevention cannot guarantee processing through closed-lid sleep, restarts or network loss. Check an entire future session with retained worker and power evidence before claiming sustained availability. Continue skipping expired slots and delayed paper inputs.

## December 31 follow-up

At 15:25 ET the scheduler reported 53 saved forecasts across 71 started slots, 18 missed and 13 paper abstentions. All 18 missed targets intersected recorded sleep at the scheduled attempt time. The system log included clamshell sleep at 14:54:58 ET and repeated maintenance sleep. This is overlap evidence, not proof of every underlying cause. A powered, open and logged-in machine is required for reliable operation. The idle assertion and scheduled wake were present. The dashboard excludes the still-open slot from its elapsed-window denominator. Both MCP gateways returned fresh read-only SPY quotes around 15:24 ET. No missing forecast was recreated.
