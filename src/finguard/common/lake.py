"""Delta Lake table locations and credentials (delta-rs / object_store).

Local tables live in Azurite (``az://<layer>/<table>``); on Azure they live in ADLS
Gen2 (``abfss://<layer>@<account>.dfs.core.windows.net/<table>``). Writers and
readers only ever call :func:`table_uri` and :func:`storage_options`.
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from typing import Any, Literal
from urllib.parse import urlparse

import polars as pl
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError

from finguard.common.config import Settings

Layer = Literal["landing", "bronze", "silver", "gold"]


def storage_options(settings: Settings) -> dict[str, str]:
    if settings.is_local:
        parts = dict(
            item.split("=", 1)
            for item in settings.storage.connection_string.get_secret_value().split(";")
            if "=" in item
        )
        # delta-rs in emulator mode targets 127.0.0.1 unless AZURITE_BLOB_STORAGE_URL is set;
        # point it at the Azurite host from the connection string (e.g. inside a container).
        endpoint = urlparse(parts.get("BlobEndpoint", "http://127.0.0.1:10000"))
        if endpoint.hostname not in (None, "127.0.0.1", "localhost"):
            os.environ.setdefault(
                "AZURITE_BLOB_STORAGE_URL", f"{endpoint.scheme}://{endpoint.netloc}"
            )
        return {
            "account_name": parts["AccountName"],
            "account_key": parts["AccountKey"],
            "use_emulator": "true",
        }
    # No keys on Azure: an Entra ID token from DefaultAzureCredential (managed identity in
    # Container Apps, `az login` on a laptop), refreshed before it expires.
    return {"account_name": settings.storage.account_name or "", "bearer_token": _storage_token()}


_TOKEN: dict[str, Any] = {}


def _storage_token() -> str:
    from azure.identity import DefaultAzureCredential

    if _TOKEN.get("expires_on", 0) - time.time() < 300:
        token = DefaultAzureCredential().get_token("https://storage.azure.com/.default")
        _TOKEN.update(token=token.token, expires_on=token.expires_on)
    return str(_TOKEN["token"])


def table_uri(settings: Settings, layer: Layer, table: str) -> str:
    path = f"{settings.storage.lake_prefix}{table}".strip("/")
    if settings.is_local:
        return f"az://{layer}/{path}"
    return f"abfss://{layer}@{settings.storage.account_name}.dfs.core.windows.net/{path}"


def write_table(
    settings: Settings,
    df: pl.DataFrame,
    layer: Layer,
    table: str,
    *,
    mode: Literal["append", "overwrite"] = "append",
    predicate: str | None = None,
    partition_by: Sequence[str] | None = None,
) -> None:
    uri = table_uri(settings, layer, table)
    partitions = list(partition_by) if partition_by else None
    options = storage_options(settings)
    if not settings.is_local:
        # Uploads over slow or unstable links: longer timeouts and more retries.
        options |= {"timeout": "600s", "retry_timeout": "900s", "max_retries": "15"}
    if mode == "append":
        write_deltalake(
            uri,
            df,
            mode="append",
            partition_by=partitions,
            storage_options=options,
            schema_mode="merge",
        )
    else:
        write_deltalake(
            uri,
            df,
            mode="overwrite",
            predicate=predicate,
            partition_by=partitions,
            storage_options=options,
            # A full refresh may change the schema; a predicate overwrite must not.
            schema_mode=None if predicate else "overwrite",
        )


def replace_where(
    settings: Settings,
    df: pl.DataFrame,
    layer: Layer,
    table: str,
    predicate: str,
    partition_by: Sequence[str] | None = None,
) -> None:
    """Idempotently replace the rows matching ``predicate`` (e.g. one day's partition)."""
    if table_exists(settings, layer, table):
        write_table(
            settings,
            df,
            layer,
            table,
            mode="overwrite",
            predicate=predicate,
            partition_by=partition_by,
        )
    else:
        write_table(settings, df, layer, table, partition_by=partition_by)


def scan_table(settings: Settings, layer: Layer, table: str) -> pl.LazyFrame:
    return pl.scan_delta(
        table_uri(settings, layer, table), storage_options=storage_options(settings)
    )


def read_table(settings: Settings, layer: Layer, table: str) -> pl.DataFrame:
    return pl.read_delta(
        table_uri(settings, layer, table), storage_options=storage_options(settings)
    )


def table_exists(settings: Settings, layer: Layer, table: str) -> bool:
    try:
        DeltaTable(table_uri(settings, layer, table), storage_options=storage_options(settings))
    except TableNotFoundError:
        return False
    return True
