# ADR 0005: Daily scoring, alert queue, API and drift monitoring

- Status: accepted
- Date: 2026-11-28

## Context

The champion model must turn into something an AML team can work with: a bounded
queue of explained alerts, a way to record decisions, and early warning when the
model stops behaving as validated. Phase 3 showed that a fixed score threshold alerted
10× the budget on 2022-09-09.

## Decisions

- **Near-real-time batch scoring per business day**, not per-event scoring. Transaction
  monitoring is usually run intraday or end of day. Point-in-time features depend on
  each account's history, so they are computed by the pipeline (`gold/tx_features`). A
  per-event online path (feature state in Redis / Azure Cache, Feast online store) is
  documented as a possible extension. `POST /score` already serves the model on
  precomputed feature vectors.
- **Alert policy = daily budget** (`FINGUARD_SERVING__ALERT_BUDGET`, 0.5 %): the top
  of each day's scores, sized to analyst capacity. The validation threshold is kept as a
  reference and its would-be alert rate is reported every day as a drift signal.
- **Alerts carry their explanation**: top 3 positive TreeSHAP contributions with feature
  values, stored with the alert (`gold/alerts`) and published on the Kafka `alerts`
  topic (consumed by the SAR copilot in phase 5). Values are strict JSON: NaN and
  infinity become null. A bug writing `NaN` was caught here.
- **Analyst decisions are data**: `POST /alerts/{id}/decision` appends to
  `gold/alert_decisions` (escalate / dismiss / sar_filed, analyst, comment, time). It is
  the audit trail and the label source for retraining.
- **API**: FastAPI, typed responses, `X-API-Key` (constant-time comparison) when
  configured. On Azure it sits behind API Management with Entra ID tokens.
- **Monitoring**: PSI per feature against the train + validation window, PSI of the score
  with bins concentrated in the top 1 %, and the **tail rate** (share of today's scores
  above the reference 99.5th percentile, 0.5 % expected). Status `alert` if the score
  PSI is significant or the tail rate exceeds 3× the expected rate.
- **Expected drift is labelled, not alarmed**: calendar (`weekday`) and history-length
  features (account age, prior events, new counterparties) drift by construction.
  They are reported but do not affect the status. Without this, every day was `alert`
  and the signal was useless.
- **Dagster**: `daily_alerts` and `daily_drift_report` are daily-partitioned assets with
  their own job and schedule. The drift check is a non-blocking warning.

## Findings

- Monitoring flags 2022-09-09 alone (tail rate 4.8 % vs 0.5 % expected). Root cause:
  64k benign weekly payments, from senders whose previous payment was exactly 7 days
  earlier, appear for the first time. In the < 7-day training window, a 7-day gap was
  rare and laundering-rich, so the model treats a weekly payer as a dormant account
  waking up. The training window is shorter than the business seasonality. Fix: train
  on several weeks, or add a regularity feature (gap vs the account's usual interval).
- History-dependent features (new counterparties, account age) are non-stationary.
  Ratio versions (new edges / total edges) would be more robust.

## Consequences

- Scoring a day takes ~20 s and monitoring ~15 s on a laptop. All 9 days take about 5 minutes.
- Alert precision and recall in the report use the synthetic ground truth as a stand-in
  for analyst outcomes; in production they would come from `gold/alert_decisions`,
  weeks later.
