"""Load ODCS data contracts and enforce them on Polars frames.

The validator works on frames whose columns are the contract's logical names and
whose values are raw strings, which is what both the CSV reader and the Kafka
consumer produce. It returns typed valid rows and raw quarantined rows annotated
with every rule they broke.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl
import yaml

DECIMAL = pl.Decimal(38, 8)
CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts"


class ContractViolation(Exception):
    """Raised when a batch breaks a dataset-level rule (header drift, circuit breaker)."""


@dataclass(frozen=True)
class Property:
    name: str
    physical_name: str
    logical_type: str
    required: bool = False
    fmt: str | None = None
    pattern: str | None = None
    minimum: float | None = None
    valid_values: tuple[str, ...] | None = None

    @classmethod
    def from_odcs(cls, raw: dict[str, Any]) -> Property:
        options = raw.get("logicalTypeOptions") or {}
        valid_values = None
        for rule in raw.get("quality") or []:
            if rule.get("rule") == "validValues":
                valid_values = tuple(str(v) for v in rule["validValues"])
        return cls(
            name=raw["name"],
            physical_name=raw.get("physicalName", raw["name"]),
            logical_type=raw.get("logicalType", "string"),
            required=bool(raw.get("required", False)),
            fmt=options.get("format"),
            pattern=options.get("pattern"),
            minimum=options.get("minimum"),
            valid_values=valid_values,
        )

    @property
    def dtype(self) -> pl.DataType:
        return {
            "string": pl.String(),
            "number": DECIMAL,
            "integer": pl.Int64(),
            "boolean": pl.Boolean(),
            "timestamp": pl.Datetime("us"),
        }[self.logical_type]

    def typed(self) -> pl.Expr:
        col = pl.col(self.name).str.strip_chars()
        match self.logical_type:
            case "string":
                return col
            case "number" | "integer":
                return col.cast(self.dtype, strict=False)
            case "boolean":
                return col.str.to_lowercase().replace_strict(
                    {"1": True, "0": False, "true": True, "false": False},
                    default=None,
                    return_dtype=pl.Boolean,
                )
            case "timestamp":
                if not self.fmt:
                    raise ValueError(f"{self.name}: timestamp needs logicalTypeOptions.format")
                return col.str.strptime(pl.Datetime("us"), self.fmt, strict=False)
        raise ValueError(f"{self.name}: unsupported logicalType {self.logical_type}")

    def errors(self) -> list[pl.Expr]:
        raw = pl.col(self.name).str.strip_chars()
        present = raw.is_not_null() & (raw != "")
        typed = self.typed()
        checks: list[tuple[pl.Expr, str]] = [(present & typed.is_null(), "invalid_type")]
        if self.required:
            checks.append((~present, "missing"))
        if self.pattern:
            checks.append((present & ~raw.str.contains(self.pattern), "pattern"))
        if self.valid_values:
            checks.append((present & ~raw.is_in(list(self.valid_values)), "invalid_value"))
        if self.minimum is not None:
            checks.append((typed < self.minimum, "below_minimum"))
        return [pl.when(cond).then(pl.lit(f"{self.name}:{code}")) for cond, code in checks]


@dataclass(frozen=True)
class DataContract:
    id: str
    name: str
    version: str
    properties: tuple[Property, ...]
    max_quarantine_ratio: float = 1.0

    @classmethod
    def load(cls, path: str | Path) -> DataContract:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        schema = doc["schema"][0]
        custom = {p["property"]: p["value"] for p in doc.get("customProperties") or []}
        return cls(
            id=doc["id"],
            name=doc["name"],
            version=str(doc["version"]),
            properties=tuple(Property.from_odcs(p) for p in schema["properties"]),
            max_quarantine_ratio=float(custom.get("maxQuarantineRatio", 1.0)),
        )

    @classmethod
    def named(cls, name: str) -> DataContract:
        return cls.load(CONTRACTS_DIR / f"{name}.odcs.yaml")

    @property
    def columns(self) -> list[str]:
        return [p.name for p in self.properties]

    @property
    def physical_header(self) -> list[str]:
        return [p.physical_name for p in self.properties]

    @property
    def string_schema(self) -> dict[str, pl.DataType]:
        return {name: pl.String() for name in self.columns}

    def check_header(self, header: list[str]) -> None:
        expected = self.physical_header
        if [h.strip() for h in header] != expected:
            raise ContractViolation(f"header drift: expected {expected}, got {header}")


@dataclass(frozen=True)
class ValidationResult:
    valid: pl.DataFrame
    quarantine: pl.DataFrame

    @property
    def total(self) -> int:
        return self.valid.height + self.quarantine.height

    @property
    def quarantine_ratio(self) -> float:
        return self.quarantine.height / self.total if self.total else 0.0


def validate(df: pl.DataFrame, contract: DataContract) -> ValidationResult:
    """Split ``df`` (contract columns as raw strings + any metadata) into valid / quarantine."""
    missing = [c for c in contract.columns if c not in df.columns]
    if missing:
        raise ContractViolation(f"missing columns: {missing}")

    error_exprs = [e for p in contract.properties for e in p.errors()]
    checked = df.with_columns(
        pl.concat_list(error_exprs).list.drop_nulls().alias("_errors"),
    )
    is_valid = pl.col("_errors").list.len() == 0

    valid = checked.filter(is_valid).with_columns(
        [p.typed().alias(p.name) for p in contract.properties]
    )
    quarantine = checked.filter(~is_valid).with_columns(pl.col("_errors").list.join("; "))
    return ValidationResult(valid=valid.drop("_errors"), quarantine=quarantine)
