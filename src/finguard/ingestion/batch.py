"""Batch channel: AMLworld ``*_Trans.csv`` file into Bronze.

- Header checked against the contract before reading (schema drift fails fast).
- Batch id = content hash of the file: re-running the same file is a no-op, and
  ``force=True`` replaces that batch's rows instead of duplicating them.
- Processed in chunks so the 5M-row file fits comfortably in memory.
- Circuit breaker: a chunk above the contract's quarantine ratio rejects the whole
  batch (its valid rows are purged, its quarantined rows kept for investigation).
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import polars as pl

from finguard.common.config import Settings
from finguard.ingestion.bronze import (
    QUARANTINE,
    TRANSACTIONS,
    IngestionReport,
    already_ingested,
    purge_batch,
    validate_and_land,
    with_metadata,
    write_log,
)
from finguard.quality.contract import ContractViolation, DataContract


def file_batch_id(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return f"batch-{digest.hexdigest()[:16]}"


def read_header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as f:
        return next(csv.reader(f))


def scan_transactions(path: Path, contract: DataContract) -> pl.LazyFrame:
    """Lazy frame of contract columns as raw strings + ``_source``/``_source_seq``."""
    contract.check_header(read_header(path))
    return (
        pl.scan_csv(path, has_header=False, skip_rows=1, schema=contract.string_schema)
        .with_row_index("_source_seq", offset=1)
        .with_columns(pl.lit(path.stem).alias("_source"))
    )


def ingest_file(
    settings: Settings,
    path: str | Path,
    contract: DataContract | None = None,
    chunk_rows: int = 500_000,
    force: bool = False,
) -> IngestionReport:
    path = Path(path)
    contract = contract or DataContract.named("transactions_raw")
    batch_id = file_batch_id(path)
    report = IngestionReport(
        batch_id=batch_id,
        channel="batch",
        source=path.name,
        contract_id=contract.id,
        contract_version=contract.version,
    )

    if not force and already_ingested(settings, batch_id):
        report.status = "skipped"
        report.message = "already ingested (use --force to replace)"
        return report

    purge_batch(settings, batch_id, (TRANSACTIONS, QUARANTINE))
    try:
        lf = scan_transactions(path, contract)
        for chunk in lf.collect_batches(chunk_size=chunk_rows):
            df = with_metadata(chunk, batch_id=batch_id, channel="batch", contract=contract)
            result = validate_and_land(settings, df, contract, report)
            if result.quarantine_ratio > contract.max_quarantine_ratio:
                raise ContractViolation(
                    f"quarantine ratio {result.quarantine_ratio:.2%} exceeds "
                    f"{contract.max_quarantine_ratio:.2%}"
                )
    except ContractViolation as exc:
        purge_batch(settings, batch_id, (TRANSACTIONS,))
        report.status = "rejected"
        report.message = str(exc)
        write_log(settings, report)
        raise

    report.status = "succeeded"
    write_log(settings, report)
    return report
