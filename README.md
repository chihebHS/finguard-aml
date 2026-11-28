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
| `POST /simulate` | what-if scoring of a described payment |
| `GET /explore` | metric × dimension aggregates over Silver |
| `GET /accounts`, `GET /accounts/{id}` | account search and money-flow profile |
| `POST /ingest` | CSV validation against the data contract, optional ingestion |

The monitoring flags 2022-09-09 alone. The root cause is a weekly payment cycle that
the < 7-day training window never contained (details in the
[model card](docs/model/model-card.md)).

![Daily monitoring](docs/model/monitoring.png)

Design: [ADR 0005](docs/adr/0005-scoring-alerting-monitoring.md).

## SAR copilot and LLM evaluation (phase 5)

```bash
# .env: FINGUARD_COPILOT__API_KEY=<groq key>   (without a key: deterministic template drafter)
uv run finguard sar-draft ALT-HI-Small_Trans:2387744     # one draft, pending analyst review
uv run finguard copilot-eval                             # golden-set evaluation -> MLflow
```

LangGraph workflow: numbered **fact sheet** from the lakehouse, with accounts and banks
pseudonymised before any LLM call → **retrieval** over a curated AML knowledge base →
**draft** → **deterministic validator** (schema, cited facts exist, no invented amount,
no identifier leak) → one revision → stored as `pending_review`. API: `POST
/alerts/{id}/sar-draft`.

| Golden set (24 alerts: 16 laundering, 8 false positives) | Template | LLM sar-v1 | LLM sar-v2 |
|---|---|---|---|
| Guardrails (schema, citations, invented amounts, ID leaks), dev set | 100 % | 100 % | 100 % |
| Decision accuracy, dev set | 62.5 % | 37.5 % | **70.8 %** |
| Laundering escalated, dev set | 56 % | 19 % | **88 %** |
| False positives closed, dev set | **75 %** | 75 % | 38 % |
| Decision accuracy, holdout set | 62.5 % | n/a | **75 %** (18/18 on completed drafts) |
| Typology accuracy, dev / holdout | **31 % / 31 %** | 19 % / n/a | 19 % / 25 % |
| Judge faithfulness / completeness (1-5), dev set | 4.96 / 4.33 | 4.75 / 4.88 | 4.38 / 4.79 |
| Latency p50 / cost per draft | 5 s / 0 | 19 s / ~0.001 USD | 21 s / ~0.001 USD |

On the holdout set, 6 of the 24 LLM drafts (all false positives, processed last) failed
because the Groq free-tier quota ran out; they count as wrong decisions above. The 18
completed drafts all had correct decisions. Model: `openai/gpt-oss-120b`; judge:
`qwen/qwen3.8-27b`.

Design and prompt iteration: [ADR 0006](docs/adr/0006-sar-copilot.md).

## Azure deployment (phase 6)

Terraform modules (`infra/terraform`) deploy ADLS Gen2, Key Vault, Event Hubs (Kafka,
optional), Log Analytics and App Insights, a budget, and the alert API on Container Apps
behind a managed identity. No keys or secrets in code or CI: RBAC, Key Vault references
and OIDC federation for GitHub Actions.

| Workflow | Purpose |
|---|---|
| `ci` | Python lint, types, unit and emulator integration tests; Next.js lint, types and build |
| `image` | build, Trivy scan, smoke test, publish to GHCR |
| `infra` | `terraform fmt` / `validate`, Trivy IaC scan |
| `deploy` | manual plan / apply / destroy on Azure (OIDC, protected environment) |

Deployed and demoed on an Azure for Students subscription (22 resources, about 1 h 30, then
`terraform destroy`). Estimated cost: under 1 USD per demo day ([cost and lessons](docs/cost.md)).
Step-by-step: [runbook](docs/runbooks/azure-demo.md). Design: [ADR 0007](docs/adr/0007-azure-deployment.md).

## Analyst console (Next.js)

```bash
cd frontend
cp .env.example .env.local      # FINGUARD_API_URL (+ FINGUARD_API_KEY for a protected API)
npm install && npm run dev      # http://localhost:3000
```

Next.js 16 (App Router, server components, server actions, Tailwind CSS, Recharts):

| Screen | What you can do |
|---|---|
| Dashboard | KPIs, score drift by day (09-09 in red), alert precision, daily status |
| Alert queue | pick a day, filter open alerts, open an investigation |
| Investigation | SHAP reasons, sender history, analyst decision, SAR copilot with highlighted citations |
| **Simulator** | describe a payment (amount, method, currencies, relationship, sender behaviour) and get the live score, whether it would be alerted, and its SHAP drivers |
| **Data explorer** | choose a metric (volume, amount, laundering rate…), a breakdown (day, method, currency, typology, hour), filters and the chart type |
| **Accounts** | search an account, see its flows, alerts and a money-flow network of its counterparties |
| **Import data** | upload a CSV, check it against the data contract (broken rules, circuit breaker), then ingest it into Bronze |

The API is called **from the server only**, so the `X-API-Key` never reaches the browser.
Pages stream their data behind `<Suspense>` (Partial Prerendering). Behind an
HTTPS-inspecting proxy or antivirus, start Next.js with `NODE_OPTIONS=--use-system-ca`.

![Analyst console](docs/linkedin/5_console.png)

Project visuals (LinkedIn carousel, 1080×1350): [docs/linkedin](docs/linkedin), regenerated by
`docs/linkedin/make_visuals.py`.

## Repository layout

```
frontend/          Next.js analyst console
src/finguard/      common (config, storage, streaming, lake), ingestion, processing,
                   quality, orchestration (Dagster), monitoring (lineage), features,
                   models, serving, copilot, evaluation
docker/            local emulator stack (profiles: default, ui, lineage)
contracts/         data contracts (ODCS YAML)
infra/terraform/   Azure infrastructure: modules (storage, keyvault, eventhubs,
                   monitoring, containerapp) and envs/azure
tests/             unit and integration tests
knowledge/         curated AML guidance for the SAR copilot
docs/              architecture, ADRs, model card, data profile, cost, runbooks
```

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0 | Foundations: config switch, emulator stack, CI | ✅ |
| 1 | Ingestion: batch + stream into Bronze, data contracts | ✅ |
| 2 | Silver / Gold (Polars + Delta), data quality, Dagster, OpenLineage | ✅ |
| 3 | Point-in-time features, LightGBM vs rules, MLflow registry, model card | ✅ |
| 4 | Daily scoring, explained alerts on Kafka, FastAPI, PSI drift monitoring | ✅ |
| 5 | SAR copilot (LangGraph, RAG, pseudonymisation, validator), golden-set LLM evaluation | ✅ |
| 6 | Terraform on Azure, managed identity, CI/CD with OIDC, cost guardrails, live demo | ✅ |
| 7 | Analyst console (Next.js 16), project visuals | ✅ |
