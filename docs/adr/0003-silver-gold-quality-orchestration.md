# ADR 0003: Silver/Gold processing, data quality, orchestration and lineage

- Status: accepted
- Date: 2026-11-28

## Context

Bronze holds contract-checked but raw transactions (possibly duplicated by replays),
plus the ground-truth laundering patterns. Downstream ML and analytics need
deduplicated, comparable (single currency) and aggregated data, rebuilt on a
schedule, with proof that nothing was lost or corrupted on the way.

## Decisions

### Engine: Polars + delta-rs, not Spark (for now)

HI-Small (5M rows) is processed end to end in about 1 minute on a laptop with Polars.
Spark would add a JVM, Hadoop/Windows friction and several GB of RAM for no gain at
this volume. The transformations are pure functions over LazyFrames (`processing/`),
so moving the large ones to Spark or Databricks (LI-Large, 180M rows) only changes
the engine, not the table design. dbt is likewise postponed: the Gold models are
small and live next to their quality checks in Python.

### Silver

- `transactions`: deduplicated on `tx_id` (latest `_ingested_at` wins). USD amounts,
  `bank:account` keys (the same account number exists in several banks),
  `is_cross_currency`, `is_self_transfer`, and the laundering `typology` /
  `attempt_id` joined from the patterns file on the payment's natural key.
- `fx_rates`: no FX table ships with the dataset, so rates are **derived from the
  data**: median implied rate of cross-currency payments against USD. The result
  matches real September 2022 rates (EUR 1.17, GBP 1.29, BTC ~11,900 USD).
- `accounts`: conformed account dimension. `laundering_attempts`: one row per
  ground-truth attempt with its match rate (100 % on HI-Small).

### Gold

- `account_daily`: flows per account and day (counts, USD, counterparties, currencies).
  Self-transfers are counted apart and excluded from flows. Base of phase 3 features.
- `daily_kpis`: volume, value, laundering rate and mix per day (monitoring).

### Data quality

Checks are plain functions (`quality/checks.py`): uniqueness, not-null, ranges, and
**reconciliations** between layers (Silver rows = unique Bronze ids, laundering labels
preserved, Gold sums = Silver sums). Results go to `gold/_dq_results`. `error` checks
stop the pipeline (CLI) or block downstream assets (Dagster); `warn` checks are
reported only. The single warning on HI-Small is the Bitcoin rate spread (28 %),
caused by tiny BTC amounts rounded at the source.

### Orchestration: Dagster

One software-defined asset per Delta table, every check declared as an asset check
(blocking for `error`), a daily job and schedule. Assets call the same step functions
as `finguard run-pipeline`, so CI and Dagster share one code path.

### Lineage: OpenLineage + Marquez

Each step emits OpenLineage START/COMPLETE/FAIL events with input and output datasets,
output schema, row count and data quality assertions. Marquez (Docker profile
`lineage`) stores and displays the graph. Emission is best effort and off by default
(`FINGUARD_LINEAGE__ENABLED=true`). On Azure, the same events can go to Microsoft
Purview or any OpenLineage-compatible backend.

## Consequences

- Full refresh per table: simple, idempotent, ~1 min for 5M rows. Incremental MERGE
  becomes worthwhile with LI-Large or continuous streaming.
- Tables are written before their checks run. A failed check blocks downstream steps,
  but the faulty table stays visible. Write-audit-publish (stage, check, then swap) is a
  possible hardening.
