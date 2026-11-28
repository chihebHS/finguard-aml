"""Bronze landing shared by the batch and streaming channels.

Tables (layer ``bronze``):
- ``transactions``: rows that honour the contract, typed, partitioned by ``tx_date``
- ``transactions_quarantine``: rows that break it, raw strings + ``_errors``
- ``_ingestion_log``: one row per batch / micro-batch (audit trail and idempotency)

Every row carries ``_tx_id`` (``<source>:<row number>``), stable across channels and
replays, so Silver can deduplicate at-least-once deliveries.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

import polars as pl
from deltalake import DeltaTable

from finguard.common.config import Settings
from finguard.common.lake import read_table, storage_options, table_exists, table_uri, write_table
from finguard.quality.contract import DataContract, ValidationResult, validate

TRANSACTIONS = "transactions"
QUARANTINE = "transactions_quarantine"
INGESTION_LOG = "_ingestion_log"


@dataclass
class IngestionReport:
    batch_id: str
    channel: str
    source: str
    contract_id: str
    contract_version: str
    status: str = "running"
    rows_total: int = 0
    rows_valid: int = 0
    rows_quarantined: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    message: str = ""

    def add(self, result: ValidationResult) -> None:
        self.rows_total += result.total
        self.rows_valid += result.valid.height
        self.rows_quarantined += result.quarantine.height


def with_metadata(
    df: pl.DataFrame, *, batch_id: str, channel: str, contract: DataContract
) -> pl.DataFrame:
    """``df`` must already hold ``_source`` and ``_source_seq``."""
    return df.with_columns(
        pl.col("_source_seq").cast(pl.Int64),
        pl.concat_str(
            [pl.col("_source"), pl.lit(":"), pl.col("_source_seq").cast(pl.String)]
        ).alias("_tx_id"),
        pl.lit(batch_id).alias("_batch_id"),
        pl.lit(channel).alias("_channel"),
        pl.lit(datetime.now(UTC)).cast(pl.Datetime("us", "UTC")).alias("_ingested_at"),
        pl.lit(contract.version).alias("_contract_version"),
    )


def validate_and_land(
    settings: Settings, df: pl.DataFrame, contract: DataContract, report: IngestionReport
) -> ValidationResult:
    result = validate(df, contract)
    report.add(result)
    if result.valid.height:
        write_table(
            settings,
            result.valid.with_columns(pl.col("timestamp").dt.date().alias("tx_date")),
            "bronze",
            TRANSACTIONS,
            partition_by=["tx_date"],
        )
    if result.quarantine.height:
        write_table(settings, result.quarantine, "bronze", QUARANTINE)
    return result


def purge_batch(settings: Settings, batch_id: str, tables: tuple[str, ...]) -> None:
    for table in tables:
        if table_exists(settings, "bronze", table):
            DeltaTable(
                table_uri(settings, "bronze", table), storage_options=storage_options(settings)
            ).delete(f"_batch_id = '{batch_id}'")


def already_ingested(settings: Settings, batch_id: str) -> bool:
    if not table_exists(settings, "bronze", INGESTION_LOG):
        return False
    log = read_table(settings, "bronze", INGESTION_LOG)
    return (
        log.filter((pl.col("batch_id") == batch_id) & (pl.col("status") == "succeeded")).height > 0
    )


def write_log(settings: Settings, report: IngestionReport) -> None:
    report.finished_at = datetime.now(UTC)
    row = pl.DataFrame([asdict(report)]).with_columns(
        pl.col("started_at", "finished_at").cast(pl.Datetime("us", "UTC"))
    )
    write_table(settings, row, "bronze", INGESTION_LOG)
