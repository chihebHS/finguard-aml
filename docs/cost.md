# Azure cost estimate ($100 credit)

Estimates for West Europe, list prices as of late 2026. Check them with the
[Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/) before
deploying. Measured costs from the demo are recorded at the bottom of this page.

## What runs where

| Component | Local (free) | Azure demo | Estimated Azure cost |
|---|---|---|---|
| Data lake | Azurite | ADLS Gen2, LRS hot, ~5 GB | < 0.20 USD / month |
| Secrets | `.env` | Key Vault (RBAC) | ~0 (0.03 USD / 10k operations) |
| Streaming | Redpanda | Event Hubs Standard, 1 TU, **demo hours only** | 0.03 USD / hour (~22 USD / month if left on) |
| Alert API | uvicorn | Container Apps consumption, 1 vCPU / 2 GiB, scale to zero | 0 within the monthly free grant (180k vCPU-s, 360k GiB-s) |
| Logs and telemetry | console | Log Analytics + App Insights, 0.5 GB/day cap | 0 within the 5 GB / month free allowance |
| Image registry | local | GitHub Container Registry (public image) | 0 |
| Orchestration | Dagster | Dagster on a laptop or in CI | 0 |
| Experiment tracking | MLflow (SQLite) | Model exported to the lake (`az://models/champion`) | included in storage |
| LLM | Groq free tier | Groq, or Azure OpenAI `gpt-4o-mini` | ~1 USD per 1,000 drafts with Azure OpenAI |
| Lineage | Marquez | not deployed (OpenLineage can target Purview) | 0 |
| Budget alerts | n/a | Consumption budget, 30 USD, e-mails at 50/80/100 % | 0 |

## Deliberately not deployed

| Service | Why not | Approximate cost |
|---|---|---|
| Azure Databricks | 5M rows run in about 1 minute with Polars | ~0.5-1 USD / cluster hour + VMs |
| Azure ML compute | training takes 7 minutes on a laptop | ~0.2-1 USD / hour |
| AKS | Container Apps covers one API | ~70 USD / month minimum |
| Microsoft Purview | Marquez demonstrates OpenLineage | ~0.4 USD / hour per capacity unit |
| API Management | the API key covers the demo; Consumption tier is the cheap path to Entra ID auth | Developer ~50 USD / month |

## Demo budget

| Scenario | Estimate |
|---|---|
| One demo day (infra up 8 h, Event Hubs on 2 h, a few hundred API calls) | < 1 USD |
| Infra left up for a month, Event Hubs off, scale to zero | ~1 USD |
| Infra left up for a month **with** Event Hubs on | ~23 USD |

Guardrails: the 30 USD resource-group budget e-mails at 50 %, 80 % and 100 % (forecast).
Event Hubs is off by default (`enable_eventhubs = false`). Logs are capped at 0.5 GB/day.
Every demo ends with `terraform destroy`.

## Measured

| Date | Duration | Components | Cost |
|---|---|---|---|
| 2026-11-28 | ~1 h 30 (apply → destroy) | 22 resources, Event Hubs off, ~50k synthetic transactions seeded, a few hundred API calls | expected < 0.50 USD; Azure for Students is not supported by the Cost Management API (HTTP 422), so check the remaining credit on the portal's Education page |

Lessons from the demo subscription (Azure for Students):
- A policy restricts deployments to five regions (`westeurope` refused): the demo runs in `germanywestcentral`.
- New Container Apps environments are created in **Express** mode, which rejects Key Vault secret
  references; secret values are passed from Key Vault through Terraform instead (ADR 0007).
- The provider's default resource-provider registration (dozens of providers) failed on a fresh
  subscription; only the nine providers the stack uses are registered.
- Upload links can be slow: Azure writes use longer timeouts and 1 MiB blocks.
