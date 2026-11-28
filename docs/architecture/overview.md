# Architecture overview

Target architecture. Phase 0 delivers the storage and streaming foundations; other
blocks are added phase by phase (see the roadmap in the README).

```mermaid
flowchart LR
    subgraph Sources
        K[IBM AMLworld CSV<br/>batch]
        P[Transaction producer<br/>stream replay]
    end

    subgraph Ingestion
        S[(Kafka API<br/>Redpanda / Event Hubs)]
    end

    subgraph Lakehouse["Lakehouse (Delta on Azurite / ADLS Gen2)"]
        B[Bronze] --> SV[Silver] --> G[Gold]
    end

    subgraph ML
        F[Feature store<br/>Feast] --> M[LightGBM + graph features]
        M --> R[MLflow registry]
    end

    subgraph Serving
        A[Scoring API<br/>FastAPI] --> Q[Alert queue]
        Q --> C[SAR copilot<br/>LangGraph + RAG]
    end

    K --> B
    P --> S --> B
    G --> F
    R --> A
    C --> E[Evaluation<br/>ML metrics + LLM eval]
    A --> MON[Monitoring<br/>Evidently, OpenTelemetry]

    O[Dagster orchestration] -.-> B & SV & G & F & M
    L[OpenLineage / Marquez] -.-> O
```

## Environment switch

| Concern | Local (free) | Azure |
|---|---|---|
| Data lake | Azurite | ADLS Gen2 |
| Streaming | Redpanda | Event Hubs (Kafka endpoint) |
| Auth | Azurite dev key | Managed identity + RBAC, Key Vault |

See [ADR 0001](../adr/0001-local-first-config-switch.md).
