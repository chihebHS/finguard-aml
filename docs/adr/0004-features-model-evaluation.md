# ADR 0004: Point-in-time features, LightGBM, budget-based evaluation, MLflow

- Status: accepted
- Date: 2026-11-28

## Context

The model must score payments for laundering risk in a way that would survive a model
validation review. That means no temporal leakage, metrics an AML team understands,
reproducible training and a controlled path to production.

## Decisions

- **Feature table in the lakehouse, not Feast (for now).** `gold/tx_features` is a Delta
  table rebuilt by the pipeline, with quality checks and lineage like every other table.
  Point-in-time correctness is built into the features themselves (left-closed
  rolling windows), so offline training needs no point-in-time join. An online store
  (Feast + Redis) only becomes useful with real-time scoring (phase 4), using the same
  feature definitions.
- **New counterparties instead of distinct counterparties.** A rolling `n_unique` is
  quadratic on hub accounts (168k payments): 58 s against 1.6 s for sums. Counting first
  payments on an edge is linear and is the actual fan-in / fan-out signal.
- **Chronological split**: train 09-02→06, validation 09-07→08, test 09-09→10. Day 1
  only feeds history; days after 09-10 are excluded (simulator artefact).
- **LightGBM** with native categoricals, early stopping on validation PR-AUC. It is fast on
  CPU, handles missing values, and gives exact TreeSHAP contributions without the `shap`
  package. Explanations are computed on all positives plus 50k negatives (TreeSHAP on
  860k rows took longer than training).
- **Evaluation by alert budget**: recall and precision when the top 0.1 / 0.5 / 1 % of
  transactions are alerted, globally and **per day**, plus PR-AUC and recall per typology.
  It is always compared with a scenario-rules baseline.
- **Daily budget over fixed threshold**: a threshold calibrated on validation alerted 10×
  the budget on a drifted test day. The operating policy is "top 0.5 % per day"; the
  threshold is logged for reference only.
- **MLflow** (SQLite locally, Azure ML-compatible URI later): params, metrics, artefacts,
  model + signature, feature-table Delta version. Registry aliases: each run becomes
  `challenger`; it is promoted to `champion` only if its test PR-AUC is strictly better.

## Consequences

- One `finguard train` run takes about 7 minutes on a laptop (2.1M training rows).
- The score drift found on 2022-09-09 becomes a requirement for phase 4 monitoring.
- Laundering rows absent from the patterns file are poorly detected (9 % recall). Next
  modelling steps: multi-hop graph features, account-level scoring, or a GNN.
