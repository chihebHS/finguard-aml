"""Single source of configuration for every component.

One variable, ``FINGUARD_ENV``, switches the whole platform between the local
emulator stack (Azurite, Redpanda) and real Azure services (ADLS Gen2, Event Hubs).
Application code never branches on the environment itself: it asks the settings
object for endpoints and credentials. See docs/adr/0001-local-first-config-switch.md.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Public, documented Azurite development key (not a secret).
# https://learn.microsoft.com/azure/storage/common/storage-use-azurite#connection-strings
AZURITE_CONNECTION_STRING = (
    "DefaultEndpointsProtocol=http;"
    "AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
    "QueueEndpoint=http://127.0.0.1:10001/devstoreaccount1;"
    "TableEndpoint=http://127.0.0.1:10002/devstoreaccount1;"
)

Environment = Literal["local", "azure"]


class StorageSettings(BaseModel):
    """Data lake storage (Azurite locally, ADLS Gen2 on Azure)."""

    connection_string: SecretStr = SecretStr(AZURITE_CONNECTION_STRING)
    account_name: str | None = None
    containers: list[str] = Field(default_factory=lambda: ["landing", "bronze", "silver", "gold"])
    # Prepended to every Delta table path; tests use it to isolate their tables.
    lake_prefix: str = ""
    # On Azure, let delta-rs reuse an `az login` session (laptop) instead of managed identity.
    use_azure_cli: bool = False

    @property
    def account_url(self) -> str:
        if not self.account_name:
            raise ValueError("storage.account_name is required to build an Azure account URL")
        return f"https://{self.account_name}.blob.core.windows.net"


class StreamingSettings(BaseModel):
    """Kafka-protocol streaming (Redpanda locally, Event Hubs Kafka endpoint on Azure)."""

    bootstrap_servers: str = "localhost:19092"
    eventhubs_namespace: str | None = None
    # Event Hubs connection string, injected from Key Vault (never committed).
    eventhubs_connection_string: SecretStr | None = None
    transactions_topic: str = "transactions.raw"
    alerts_topic: str = "alerts"
    partitions: int = 3

    @property
    def topics(self) -> list[str]:
        return [self.transactions_topic, self.alerts_topic]


class LineageSettings(BaseModel):
    """OpenLineage backend (Marquez locally). Disabled unless explicitly turned on."""

    enabled: bool = False
    url: str = "http://localhost:5000"
    namespace: str = "finguard"


class MlSettings(BaseModel):
    """Experiment tracking and model registry (local SQLite; Azure ML URI on Azure)."""

    tracking_uri: str = "sqlite:///mlflow.db"
    experiment: str = "finguard-aml"
    registered_model: str = "finguard-aml-lgbm"


class ServingSettings(BaseModel):
    """Alerting policy and API protection."""

    alert_budget: float = 0.005  # share of each day's transactions sent to analysts
    # Required X-API-Key header when set. On Azure: Entra ID behind API Management.
    api_key: SecretStr | None = None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FINGUARD_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Environment = "local"
    storage: StorageSettings = Field(default_factory=StorageSettings)
    streaming: StreamingSettings = Field(default_factory=StreamingSettings)
    lineage: LineageSettings = Field(default_factory=LineageSettings)
    ml: MlSettings = Field(default_factory=MlSettings)
    serving: ServingSettings = Field(default_factory=ServingSettings)

    @property
    def is_local(self) -> bool:
        return self.env == "local"

    @model_validator(mode="after")
    def _check_azure_requirements(self) -> Settings:
        if self.env == "azure":
            missing = [
                name
                for name, value in {
                    "FINGUARD_STORAGE__ACCOUNT_NAME": self.storage.account_name,
                    "FINGUARD_STREAMING__EVENTHUBS_NAMESPACE": self.streaming.eventhubs_namespace,
                    "FINGUARD_STREAMING__EVENTHUBS_CONNECTION_STRING": (
                        self.streaming.eventhubs_connection_string
                    ),
                }.items()
                if not value
            ]
            if missing:
                raise ValueError(f"env=azure requires: {', '.join(missing)}")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
