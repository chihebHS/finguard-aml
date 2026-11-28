import pytest
from pydantic import ValidationError

from finguard.common.config import AZURITE_CONNECTION_STRING, Settings
from finguard.common.storage import get_blob_service_client
from finguard.common.streaming import kafka_config


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: pytest.TempPathFactory) -> None:
    """Ignore the developer's .env and FINGUARD_* variables."""
    import os

    for key in list(os.environ):
        if key.startswith("FINGUARD_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)


AZURE_ENV = {
    "FINGUARD_ENV": "azure",
    "FINGUARD_STORAGE__ACCOUNT_NAME": "stfinguarddev",
    "FINGUARD_STREAMING__EVENTHUBS_NAMESPACE": "evhns-finguard-dev",
    "FINGUARD_STREAMING__EVENTHUBS_CONNECTION_STRING": "Endpoint=sb://fake/;SharedAccessKey=x",
}


def test_defaults_target_local_emulators() -> None:
    s = Settings()
    assert s.is_local
    assert s.storage.connection_string.get_secret_value() == AZURITE_CONNECTION_STRING
    assert s.streaming.bootstrap_servers == "localhost:19092"
    assert s.storage.containers == ["landing", "bronze", "silver", "gold", "models"]


def test_azure_requires_cloud_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINGUARD_ENV", "azure")
    with pytest.raises(ValidationError, match="FINGUARD_STORAGE__ACCOUNT_NAME"):
        Settings()


def test_azure_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in AZURE_ENV.items():
        monkeypatch.setenv(key, value)
    s = Settings()
    assert not s.is_local
    assert s.storage.account_url == "https://stfinguarddev.blob.core.windows.net"


def test_secrets_are_not_leaked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in AZURE_ENV.items():
        monkeypatch.setenv(key, value)
    assert "SharedAccessKey" not in repr(Settings())


def test_kafka_config_local() -> None:
    assert kafka_config(Settings()) == {
        "bootstrap.servers": "localhost:19092",
        "client.id": "finguard",
    }


def test_kafka_config_azure_uses_sasl_ssl(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in AZURE_ENV.items():
        monkeypatch.setenv(key, value)
    cfg = kafka_config(Settings())
    assert cfg["bootstrap.servers"] == "evhns-finguard-dev.servicebus.windows.net:9093"
    assert cfg["security.protocol"] == "SASL_SSL"
    assert cfg["sasl.username"] == "$ConnectionString"


def test_local_blob_client_points_to_azurite() -> None:
    client = get_blob_service_client(Settings())
    assert client.account_name == "devstoreaccount1"
    assert client.url.startswith("http://127.0.0.1:10000")


def test_azure_lake_uses_cached_entra_token(monkeypatch: pytest.MonkeyPatch) -> None:
    import time
    from unittest import mock

    from finguard.common import lake

    for key, value in AZURE_ENV.items():
        monkeypatch.setenv(key, value)
    lake._TOKEN.clear()
    token = mock.Mock(token="tok", expires_on=time.time() + 3600)
    with mock.patch("azure.identity.DefaultAzureCredential") as credential:
        credential.return_value.get_token.return_value = token
        options = lake.storage_options(Settings())
        lake.storage_options(Settings())
    assert options == {"account_name": "stfinguarddev", "bearer_token": "tok"}
    assert credential.return_value.get_token.call_count == 1  # cached until near expiry
    assert "account_key" not in options
    lake._TOKEN.clear()
