# ADR 0001: Local-first stack, switched to Azure by configuration

- Status: accepted
- Date: 2026-11-28

## Context

The project runs on a $100 Azure credit. Running Databricks, Event Hubs or AKS
continuously would exhaust it within weeks. The platform must still be deployable
on real Azure services, and the code must not fork into "local" and "cloud" versions.

## Decision

- Every external dependency is reached through a protocol that has both a free
  local implementation and an Azure implementation:
  - Blob API: Azurite ↔ ADLS Gen2
  - Kafka protocol: Redpanda ↔ Event Hubs Kafka endpoint
  - (later) SQL: SQL Server container ↔ Azure SQL free offer, Spark/Delta local ↔ Databricks
- A single settings object (`finguard.common.config.Settings`, pydantic-settings)
  is the only place that knows about the environment. `FINGUARD_ENV=local|azure`
  selects endpoints and authentication.
- On Azure, storage uses `DefaultAzureCredential` (managed identity + RBAC, no keys).
  The Event Hubs connection string is injected from Key Vault; moving to
  OAuth (Entra ID) for Kafka is a follow-up.
- Settings validation fails fast when `env=azure` is missing required values.

## Consequences

- Day-to-day development, tests and CI cost nothing.
- Azure resources are created by Terraform only for demos and destroyed afterwards.
- Emulator gaps (e.g. Azurite has no hierarchical namespace) must be kept in mind:
  code uses the Blob API, which ADLS Gen2 also exposes.
