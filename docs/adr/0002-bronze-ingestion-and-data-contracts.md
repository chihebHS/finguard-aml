# ADR 0002: Bronze ingestion, data contracts and idempotency

- Status: accepted
- Date: 2026-11-28

## Context

Transactions arrive through two channels: a batch file export (IBM AMLworld
`*_Trans.csv`, 5M rows for HI-Small) and a stream (Kafka). Bad upstream data must
not silently reach models, re-runs must not duplicate rows, and both channels must
land in one consistent Bronze table.

## Decision

- **Data contract as code**: `contracts/transactions_raw.odcs.yaml` follows the Open
  Data Contract Standard v3. A small in-house validator (`finguard.quality.contract`)
  enforces types, required fields, patterns, allowed values and minimums with Polars
  expressions. Both channels call the same validator.
- **Quarantine, not drop**: rows breaking the contract go to
  `bronze/transactions_quarantine` with every broken rule listed in `_errors`.
- **Circuit breaker**: when a chunk exceeds `maxQuarantineRatio` (1%), the whole batch is
  rejected and its valid rows purged: a mostly broken file signals an upstream incident.
- **Header drift** is checked before reading; columns are matched by position because
  the source header repeats `Account`.
- **Idempotency**: the batch id is the SHA-256 of the file. A succeeded batch is skipped;
  `--force` deletes that batch's rows and reloads them.
- **Stable row id**: `_tx_id = <source file>:<row number>` is identical whether a row came
  by batch or stream, so Silver deduplicates at-least-once deliveries.
- **At-least-once streaming**: the consumer commits Kafka offsets only after the Bronze
  write succeeded.
- **Audit**: every batch and micro-batch writes a row to `bronze/_ingestion_log`
  (counts, status, contract version, timings).
- **Engine**: Polars + delta-rs (no JVM) for ingestion. Amounts are `Decimal(38,8)`,
  never floats.

## Consequences

- Ingesting 20k rows takes ~3 s locally; the 5M-row file is processed in 500k-row chunks.
- Duplicates can exist in Bronze by design (replays, both channels); Silver owns dedup.
- datacontract-cli or Great Expectations could replace the in-house validator later;
  the ODCS file stays the source of truth.
