# ADR 0007: Azure deployment: Terraform, identities, CI/CD and cost guardrails

- Status: accepted
- Date: 2026-11-28

## Context

The platform runs locally on emulators (ADR 0001). The cloud deployment must show
production practices: infrastructure as code, no secrets in code or CI, least-privilege
access, observability and cost control. It must also fit a $100 credit, so the
environment is created for demos and destroyed afterwards.

## Decisions

- **Terraform** (azurerm 4.x) with small modules: `storage`, `keyvault`, `eventhubs`,
  `monitoring` (Log Analytics, App Insights, budget) and `containerapp`, composed in
  `envs/azure`. Local state for a solo demo; the `deploy` workflow uses an `azurerm`
  remote state backend with Entra ID auth.
- **No keys anywhere**: the lake has shared keys disabled. The API uses a
  **user-assigned managed identity** (*Storage Blob Data Contributor* on the lake, *Key
  Vault Secrets User* on the vault). Locally, `az login` gives the same RBAC path. delta-rs
  gets an Entra ID token from `DefaultAzureCredential`, cached until near expiry, so the same code
  runs with managed identity and on a laptop.
- **Secrets in Key Vault (RBAC mode)**: a generated API key and the Event Hubs connection
  string, injected into Container Apps as Key Vault references. The LLM key is **never in
  Terraform** (the state would contain it): an operator stores it in Key Vault and
  enables the copilot afterwards.
- **Model delivery**: the champion is exported from MLflow (native LightGBM file +
  metadata) to `az://models/champion`, and the API loads it at start-up. No tracking
  server runs in the cloud. Exported and registry predictions were checked identical.
- **Compute**: Azure Container Apps, consumption plan, scale to zero (inside the free
  grant). The image is built by GitHub Actions, scanned with Trivy (fails on fixable
  critical CVEs), smoke-tested and published to GHCR. It runs as a non-root user.
- **CI/CD**: `ci` (lint, types, unit and emulator integration tests), `image`, `infra`
  (fmt, validate, Trivy IaC scan), and a manual `deploy` workflow (plan / apply /
  destroy) authenticated by **OIDC federation** to a GitHub environment with a required
  reviewer.
- **Cost guardrails**: 30 USD resource-group budget with e-mail alerts; Event Hubs
  Standard (the cheapest tier with Kafka) off by default; Log Analytics capped at
  0.5 GB/day; lifecycle tiering of landing files; `terraform destroy` after each demo.
  Estimates are in [docs/cost.md](../cost.md).

## Adjustments after the first live deployment

- **Express environments**: new Container Apps environments are created in Express mode, which
  rejects Key Vault secret *references*. Key Vault remains the source of truth, but Terraform
  reads the values and stores them in the app's encrypted secret store. Consequence: secret
  values sit in the Terraform state, which must stay protected (remote state with Entra ID auth
  in CI). Target: a Standard environment with Key Vault references, or app-side Key Vault reads
  with the managed identity.
- **Region policy** on the subscription (five allowed regions): `germanywestcentral`.
- **Targeted resource-provider registration** (nine providers) instead of the provider default.
- **Operator toolbox image** (`infra/ops/Dockerfile`: FinGuard CLI + Azure CLI + Terraform) for
  workstations whose antivirus intercepts HTTPS; sign-in by device code, credentials in a local
  Docker volume deleted after the demo.

## Accepted risks

- **Key Vault and storage are reachable from public networks** (Trivy AVD-AZU-0013, annotated
  in code). Access still needs an Entra ID identity with an RBAC role, and there are no keys.
  Consumption-plan Container Apps have no fixed egress IP and are not a trusted Azure service,
  so a deny-by-default network ACL would break secret references. A VNet and private
  endpoints are beyond the budget. Production target: workload-profile Container Apps
  environment in a VNet, private endpoints for Key Vault and ADLS, `default_action = "Deny"`.

## Consequences

- A demo costs under 1 USD; the infrastructure left idle costs about 1 USD a month.
- Databricks, Azure ML, AKS, Purview and API Management are documented alternatives,
  not deployed (cost table in docs/cost.md).
- Data seeding and model publication are operator steps (runbook), not yet pipeline
  steps in the cloud. The next step would be a Container Apps job running the Dagster
  daily schedule.
