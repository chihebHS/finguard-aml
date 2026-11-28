# FinGuard AML

End-to-end **anti-money-laundering transaction monitoring** platform: ingestion,
lakehouse, data quality, feature engineering, ML scoring, a GenAI copilot that drafts
suspicious activity reports (SAR), and evaluation and monitoring of the whole AI system.

It runs entirely on free local emulators, and on Azure through a configuration switch
on a $100 budget ([ADR 0001](docs/adr/0001-local-first-config-switch.md)).

- Architecture: [docs/architecture/overview.md](docs/architecture/overview.md)
- Dataset: IBM *Transactions for Anti Money Laundering* (AMLworld, synthetic, Kaggle)

## Quickstart (Windows / macOS / Linux)

Prerequisites: Docker Desktop, [uv](https://docs.astral.sh/uv/). uv installs Python 3.11
for the project; your system Python is not touched.

```bash
uv sync                                         # Python 3.11 venv + dependencies
docker compose -f docker/compose.yaml up -d --wait
uv run finguard bootstrap                       # lake containers + Kafka topics
uv run finguard doctor                          # connectivity check
uv run pytest                                   # unit + integration tests
```

If `uv` fails with `invalid peer certificate: UnknownIssuer` (antivirus or proxy doing
TLS inspection), use the OS certificate store: add `--native-tls`, or set
`UV_NATIVE_TLS=1` once in your environment.

Optional Kafka UI: `docker compose -f docker/compose.yaml --profile ui up -d`, then
http://localhost:8080.

## Ingestion (phase 1)

```bash
uv run finguard sample --rows 20000              # synthetic file in AMLworld format
uv run finguard ingest-batch data/raw/sample_Trans.csv          # batch -> Bronze
uv run finguard produce data/raw/sample_Trans.csv --limit 3000  # replay into Kafka
uv run finguard consume --idle-timeout 10                       # Kafka -> Bronze
```

Each row is checked against the data contract
[`contracts/transactions_raw.odcs.yaml`](contracts/transactions_raw.odcs.yaml). Valid rows
land in `bronze/transactions` (Delta, partitioned by day). Invalid rows go to
`bronze/transactions_quarantine` with the rules they broke. Every run is recorded in
`bronze/_ingestion_log`. Re-running a file is a no-op (`--force` replaces it). Design:
[ADR 0002](docs/adr/0002-bronze-ingestion-and-data-contracts.md).

### Real dataset

Download `HI-Small_Trans.csv` (~475 MB, 5M rows) and `HI-Small_Patterns.txt` from the
Kaggle dataset *IBM Transactions for Anti Money Laundering (AML)* into `data/raw/`
(git-ignored), then run `uv run finguard ingest-batch data/raw/HI-Small_Trans.csv`.
Profile of the loaded data: [docs/data/hi-small-profile.md](docs/data/hi-small-profile.md).

## Silver, Gold, quality and lineage (phase 2)

```bash
uv run finguard ingest-patterns data/raw/HI-Small_Patterns.txt  # ground-truth attempts
uv run finguard run-pipeline                                    # Silver + Gold, ~1 min on 5M rows
uv run dagster dev -m finguard.orchestration.definitions         # Dagster UI: http://localhost:3000
```

| Table | Content |
|---|---|
| `silver/transactions` | deduplicated, USD amounts, account keys, flags, laundering typology |
| `silver/fx_rates` | currency rates derived from cross-currency payments |
| `silver/accounts`, `silver/laundering_attempts` | account dimension, ground-truth attempts |
| `gold/account_daily`, `gold/daily_kpis` | per-account daily flows, monitoring KPIs |
| `gold/_dq_results` | every data quality check result |

Every table has quality checks, including reconciliations between layers. Failing
`error` checks stop the pipeline and block downstream Dagster assets. To see lineage
in Marquez:

```bash
docker compose -f docker/compose.yaml --profile lineage up -d   # UI: http://localhost:3001
$env:FINGUARD_LINEAGE__ENABLED="true"; uv run finguard run-pipeline
```

![Marquez lineage of gold/account_daily](docs/architecture/img/marquez-lineage.jpg)

Design: [ADR 0003](docs/adr/0003-silver-gold-quality-orchestration.md).

## Features and model (phase 3)

```bash
uv run finguard train                                   # ~7 min: train, evaluate, register
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5050  # http://localhost:5050
```

59 point-in-time features (sender / receiver behaviour over 1h-24h-72h, new
counterparties, reciprocal edges, pass-through) in `gold/tx_features`, then a LightGBM
model tracked in MLflow with champion/challenger aliases.

| Test set (09-09 → 09-10) | Model | Rules baseline |
|---|---|---|
| PR-AUC | **0.343** | 0.145 |
| Precision with 0.1 % of transactions alerted | **41.5 %** | 11.4 % |
| Recall with 0.5 % of each day's transactions alerted | **54.6 %** | 43.0 % |

Details, typology recall and known issues (including a score drift found on 09-09):
[model card](docs/model/model-card.md) · design: [ADR 0004](docs/adr/0004-features-model-evaluation.md).

## Scoring, alert API and monitoring (phase 4)

```bash
uv run finguard score            # score every day; top 0.5 % per day -> gold/alerts + Kafka `alerts`
uv run finguard monitor          # PSI per feature, score drift, tail rate, alert precision
uv run finguard serve            # alert API: http://127.0.0.1:8000/docs
```

| Endpoint | Purpose |
|---|---|
| `GET /alerts?date=` | the day's alert queue, ranked, with SHAP reasons and decision status |
| `GET /alerts/{id}` | one alert plus the sender's last 10 payments |
| `POST /alerts/{id}/decision` | analyst decision (escalate / dismiss / sar_filed), audit trail and future labels |
| `POST /score` | score feature vectors on demand |
| `GET /model`, `GET /monitoring` | champion version and metrics, daily drift report |

The monitoring flags 2022-09-09 alone. The root cause is a weekly payment cycle that
the < 7-day training window never contained (details in the
[model card](docs/model/model-card.md)).

![Daily monitoring](docs/model/monitoring.png)

Design: [ADR 0005](docs/adr/0005-scoring-alerting-monitoring.md).

## Repository layout

```
src/finguard/      common (config, storage, streaming, lake), ingestion, processing,
                   quality, orchestration (Dagster), monitoring (lineage), features,
                   models, serving, copilot, evaluation
docker/            local emulator stack (profiles: default, ui, lineage)
contracts/         data contracts (ODCS YAML)
infra/terraform/   Azure infrastructure (modules + envs)
tests/             unit and integration tests
docs/              architecture, ADRs, model/data cards, runbooks
```

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0 | Foundations: config switch, emulator stack, CI | ✅ |
| 1 | Ingestion: batch + stream into Bronze, data contracts | ✅ |
| 2 | Silver / Gold (Polars + Delta), data quality, Dagster, OpenLineage | ✅ |
| 3 | Point-in-time features, LightGBM vs rules, MLflow registry, model card | ✅ |
| 4 | Daily scoring, explained alerts on Kafka, FastAPI, PSI drift monitoring | ✅ |
| 5 | SAR copilot (RAG, PII guardrails), LLM evaluation | |
| 6 | Terraform on Azure, cost report, demo | |
