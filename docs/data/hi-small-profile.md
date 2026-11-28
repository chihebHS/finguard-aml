# Data profile: IBM AMLworld HI-Small (Bronze, 2026-11-28)

Ingested with `finguard ingest-batch data/raw/HI-Small_Trans.csv` in ~16 s
(chunks of 500k rows, Polars + delta-rs on Azurite).

| Metric | Value |
|---|---|
| Rows | 5,078,345 (0 quarantined, contract v1.0.0) |
| Unique `_tx_id` | 5,078,345 |
| Period | 2022-09-01 00:00 → 2022-09-18 16:18 |
| Laundering rows | 5,177 (0.102 %) |
| Source accounts | 496,995 |
| Cross-currency payments | 72,170 |

## Findings that shape the next phases

1. **Tail artefact, leakage risk.** After 2022-09-10, volume collapses (from ~200k–1.1M
   rows/day down to a few hundred) and most remaining rows are laundering (e.g. 232 of 396
   on 09-11). The simulator finishes ongoing laundering attempts after normal activity has
   stopped. A model would learn "late date = laundering". **Phase 3: time-based split
   on 09-01 → 09-10 only, and no absolute-date features.**
2. **Extreme imbalance** (~1 in 1,000): evaluate with PR-AUC, recall at a fixed alert
   budget and precision@k, never accuracy or ROC-AUC alone.
3. **Payment format is a strong but suspicious signal**: ACH has a 0.75 % laundering rate,
   Reinvestment and Wire 0 %. Keep it, but check the model is not a format lookup table.
4. **Day 1 holds 1.1M rows** (22 % of the data), likely a simulation warm-up. Inspect before
   using it for behavioural baselines.

Daily volumes:

| Date | Rows | Laundering |
|---|---|---|
| 09-01 | 1,114,921 | 322 |
| 09-02 | 754,449 | 408 |
| 09-03 | 207,382 | 391 |
| 09-04 | 207,430 | 407 |
| 09-05 → 09-09 | 482k–654k / day | 471–539 / day |
| 09-10 | 208,325 | 442 |
| 09-11 → 09-18 | 11–396 / day | 8–232 / day |
