"""Batch and streaming ingestion into Bronze, end to end on the emulator stack."""

from pathlib import Path

import polars as pl
import pytest

from finguard.common.config import Settings
from finguard.common.lake import read_table
from finguard.ingestion.batch import ingest_file
from finguard.ingestion.bronze import INGESTION_LOG, QUARANTINE, TRANSACTIONS
from finguard.ingestion.sample import write_sample
from finguard.ingestion.stream import consume_to_bronze, produce_file
from finguard.quality.contract import ContractViolation

pytestmark = pytest.mark.integration


def test_batch_ingestion_is_idempotent(settings: Settings, tmp_path: Path) -> None:
    path = write_sample(tmp_path / "it_Trans.csv", rows=3_000, seed=3, corrupt_rate=0.005)

    first = ingest_file(settings, path, chunk_rows=1_000)
    assert first.status == "succeeded"
    assert first.rows_total == 3_000
    assert first.rows_quarantined > 0

    assert ingest_file(settings, path).status == "skipped"
    forced = ingest_file(settings, path, force=True)
    assert forced.status == "succeeded"

    bronze = read_table(settings, "bronze", TRANSACTIONS)
    assert bronze.height == first.rows_valid  # replaced, not duplicated
    assert bronze["_tx_id"].n_unique() == bronze.height
    assert read_table(settings, "bronze", QUARANTINE).height == first.rows_quarantined
    log = read_table(settings, "bronze", INGESTION_LOG)
    assert log.filter(pl.col("status") == "succeeded").height == 2


def test_circuit_breaker_rejects_bad_file(settings: Settings, tmp_path: Path) -> None:
    path = write_sample(tmp_path / "bad_Trans.csv", rows=2_000, seed=4, corrupt_rate=0.10)
    with pytest.raises(ContractViolation, match="quarantine ratio"):
        ingest_file(settings, path)

    log = read_table(settings, "bronze", INGESTION_LOG)
    assert log["status"].to_list() == ["rejected"]
    bronze = read_table(settings, "bronze", TRANSACTIONS)
    assert bronze.height == 0  # valid rows of the rejected batch were purged


def test_stream_lands_in_bronze_with_stable_ids(settings: Settings, tmp_path: Path) -> None:
    path = write_sample(tmp_path / "stream_Trans.csv", rows=500, seed=5, corrupt_rate=0.0)

    assert produce_file(settings, path) == 500
    report = consume_to_bronze(
        settings, group_id="it-bronze", idle_timeout=5, flush_interval=1, batch_size=200
    )
    assert report.messages == 500
    assert report.rows_valid == 500

    bronze = read_table(settings, "bronze", TRANSACTIONS)
    assert set(bronze["_channel"]) == {"stream"}
    assert sorted(bronze["_tx_id"]) == sorted(f"stream_Trans:{i}" for i in range(1, 501))
