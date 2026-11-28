from decimal import Decimal

import polars as pl
import pytest

from finguard.ingestion.sample import HEADER, generate
from finguard.quality.contract import ContractViolation, DataContract, validate

CONTRACT = DataContract.named("transactions_raw")
GOOD = [
    "2022/09/01 00:20",
    "010",
    "8000EBD30",
    "010",
    "8000EBD30",
    "3697.34",
    "US Dollar",
    "3697.34",
    "US Dollar",
    "Reinvestment",
    "0",
]


def frame(*rows: list[str | None]) -> pl.DataFrame:
    return pl.DataFrame(
        [dict(zip(CONTRACT.columns, r, strict=True)) for r in rows],
        schema=CONTRACT.string_schema,
    )


def with_field(index: int, value: str | None) -> list[str | None]:
    row: list[str | None] = list(GOOD)
    row[index] = value
    return row


def test_contract_loads_from_odcs() -> None:
    assert CONTRACT.version == "1.0.0"
    assert CONTRACT.physical_header == HEADER
    assert CONTRACT.max_quarantine_ratio == 0.01
    assert CONTRACT.columns[0] == "timestamp"


def test_valid_row_is_typed() -> None:
    result = validate(frame(GOOD), CONTRACT)
    assert result.quarantine.height == 0
    row = result.valid.row(0, named=True)
    assert row["amount_paid"] == Decimal("3697.34")
    assert row["is_laundering"] is False
    assert result.valid.schema["timestamp"] == pl.Datetime("us")


@pytest.mark.parametrize(
    ("index", "value", "expected"),
    [
        (0, "2022-13-45", "timestamp:invalid_type"),
        (2, "", "from_account:missing"),
        (2, "not-hex!", "from_account:pattern"),
        (5, "12,5O", "amount_received:invalid_type"),
        (7, "-5.00", "amount_paid:below_minimum"),
        (6, "Dogecoin", "receiving_currency:invalid_value"),
        (10, "maybe", "is_laundering:invalid_type"),
    ],
)
def test_rule_violations_are_quarantined(index: int, value: str, expected: str) -> None:
    result = validate(frame(GOOD, with_field(index, value)), CONTRACT)
    assert result.valid.height == 1
    assert result.quarantine.height == 1
    assert expected in result.quarantine["_errors"][0]


def test_all_errors_of_a_row_are_reported() -> None:
    row = with_field(6, "Dogecoin")
    row[7] = "-1"
    errors = validate(frame(row), CONTRACT).quarantine["_errors"][0]
    assert "receiving_currency:invalid_value" in errors
    assert "amount_paid:below_minimum" in errors


def test_header_drift_is_rejected() -> None:
    with pytest.raises(ContractViolation, match="header drift"):
        CONTRACT.check_header([*HEADER[:-1], "Label"])


def test_missing_column_is_rejected() -> None:
    with pytest.raises(ContractViolation, match="missing columns"):
        validate(frame(GOOD).drop("payment_format"), CONTRACT)


def test_sample_generator_matches_contract() -> None:
    rows = generate(2_000, seed=7)
    assert rows == generate(2_000, seed=7)  # deterministic
    result = validate(frame(*rows), CONTRACT)
    assert result.quarantine.height == 0
    assert result.valid["is_laundering"].sum() > 0


def test_sample_generator_corruption_is_caught() -> None:
    result = validate(frame(*generate(5_000, seed=1, corrupt_rate=0.02)), CONTRACT)
    assert 0.01 < result.quarantine_ratio < 0.03
