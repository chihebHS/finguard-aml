"""AMLworld ``*_Patterns.txt``: ground-truth laundering attempts into Bronze.

Format: blocks of transaction rows (same layout as ``*_Trans.csv``) framed by
``BEGIN LAUNDERING ATTEMPT - <TYPOLOGY>[: <detail>]`` and ``END LAUNDERING ATTEMPT``.
Each row is typed with the same data contract as the transactions.
"""

from __future__ import annotations

import csv
from pathlib import Path

import polars as pl

from finguard.common.config import Settings
from finguard.common.lake import write_table
from finguard.quality.contract import ContractViolation, DataContract, validate

PATTERNS = "laundering_patterns"
_BEGIN = "BEGIN LAUNDERING ATTEMPT - "


def parse_patterns(path: str | Path, contract: DataContract) -> pl.DataFrame:
    """Rows as raw strings plus ``attempt_id``, ``typology`` and ``detail``."""
    path = Path(path)
    records: list[dict[str, str | None]] = []
    attempt: dict[str, str | None] | None = None
    count = 0

    with path.open(newline="", encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            if line.startswith(_BEGIN):
                count += 1
                typology, _, detail = line[len(_BEGIN) :].partition(":")
                attempt = {
                    "attempt_id": f"{path.stem}:{count}",
                    "typology": typology.strip(),
                    "detail": detail.strip() or None,
                }
            elif line.startswith("END LAUNDERING ATTEMPT"):
                attempt = None
            else:
                if attempt is None:
                    raise ContractViolation(f"{path.name}:{line_no}: row outside an attempt block")
                values = next(csv.reader([line]))
                if len(values) != len(contract.columns):
                    raise ContractViolation(f"{path.name}:{line_no}: expected 11 fields")
                records.append({**dict(zip(contract.columns, values, strict=True)), **attempt})

    schema = {**contract.string_schema, "attempt_id": pl.String(), "typology": pl.String()}
    schema["detail"] = pl.String()
    return pl.DataFrame(records, schema=schema)


def ingest_patterns(
    settings: Settings, path: str | Path, contract: DataContract | None = None
) -> pl.DataFrame:
    """Full refresh of ``bronze/laundering_patterns``; returns the typed rows."""
    contract = contract or DataContract.named("transactions_raw")
    result = validate(parse_patterns(path, contract), contract)
    if result.quarantine.height:
        raise ContractViolation(
            f"{result.quarantine.height} pattern rows break the contract: "
            f"{result.quarantine['_errors'].head(3).to_list()}"
        )
    df = result.valid.with_columns(pl.lit(Path(path).name).alias("_source"))
    write_table(settings, df, "bronze", PATTERNS, mode="overwrite")
    return df
