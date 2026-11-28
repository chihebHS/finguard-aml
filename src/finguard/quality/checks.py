"""Data quality checks for Silver and Gold tables.

Checks are plain functions over Polars frames, so they run the same way from the CLI,
from Dagster asset checks and from unit tests. ``error`` failures block downstream
assets; ``warn`` failures are reported only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import polars as pl

Severity = Literal["error", "warn"]


@dataclass(frozen=True)
class CheckResult:
    name: str
    table: str
    passed: bool
    severity: Severity
    observed: float
    expectation: str


def unique(df: pl.DataFrame, cols: Sequence[str], table: str) -> CheckResult:
    duplicates = df.height - df.select(cols).n_unique()
    return CheckResult(
        f"unique_{'_'.join(cols)}", table, duplicates == 0, "error", duplicates, "0 duplicates"
    )


def not_null(df: pl.DataFrame, cols: Sequence[str], table: str) -> CheckResult:
    nulls = int(df.select(pl.sum_horizontal(pl.col(c).null_count() for c in cols)).item())
    return CheckResult("not_null", table, nulls == 0, "error", nulls, f"no nulls in {list(cols)}")


def at_least(
    name: str, table: str, observed: float, minimum: float, severity: Severity = "error"
) -> CheckResult:
    return CheckResult(name, table, observed >= minimum, severity, observed, f">= {minimum}")


def at_most(
    name: str, table: str, observed: float, maximum: float, severity: Severity = "error"
) -> CheckResult:
    return CheckResult(name, table, observed <= maximum, severity, observed, f"<= {maximum}")


def reconciles(
    name: str, table: str, observed: float, expected: float, rel_tol: float = 0.0
) -> CheckResult:
    diff = abs(observed - expected)
    ok = diff <= rel_tol * max(abs(expected), 1.0)
    return CheckResult(name, table, ok, "error", observed, f"== {expected} (rel tol {rel_tol})")


def _num(value: object) -> float:
    return float(value) if isinstance(value, int | float) else 0.0


# --- suites -----------------------------------------------------------------------------


def fx_rates_checks(fx: pl.DataFrame, currencies_in_use: set[str]) -> list[CheckResult]:
    t = "silver/fx_rates"
    missing = currencies_in_use - set(fx["currency"])
    return [
        at_most("all_currencies_covered", t, len(missing), 0),
        at_least("rates_positive", t, _num(fx["usd_per_unit"].min()), 1e-12),
        # Warn only: tiny Bitcoin amounts are rounded at the source, widening its spread.
        at_most("rate_spread", t, _num(fx["spread"].max()), 0.05, "warn"),
    ]


def silver_transactions_checks(
    silver: pl.DataFrame, bronze_unique_ids: int, bronze_laundering: int
) -> list[CheckResult]:
    t = "silver/transactions"
    required = [
        "tx_id",
        "timestamp",
        "from_account_id",
        "to_account_id",
        "amount_paid_usd",
        "amount_received_usd",
        "is_laundering",
    ]
    return [
        unique(silver, ["tx_id"], t),
        not_null(silver, required, t),
        at_least(
            "amounts_non_negative",
            t,
            float(
                silver.select(
                    pl.min_horizontal("amount_paid_usd", "amount_received_usd").min()
                ).item()
                or 0
            ),
            0,
        ),
        reconciles("rows_match_bronze_unique_ids", t, silver.height, bronze_unique_ids),
        reconciles(
            "laundering_labels_preserved", t, int(silver["is_laundering"].sum()), bronze_laundering
        ),
    ]


def accounts_checks(accounts: pl.DataFrame, silver: pl.DataFrame) -> list[CheckResult]:
    t = "silver/accounts"
    expected = pl.concat([silver["from_account_id"], silver["to_account_id"]]).n_unique()
    return [
        unique(accounts, ["account_id"], t),
        reconciles("covers_all_transaction_accounts", t, accounts.height, expected),
    ]


def attempts_checks(attempts: pl.DataFrame) -> list[CheckResult]:
    t = "silver/laundering_attempts"
    rows = int(attempts["n_pattern_rows"].sum())
    matched = int(attempts["n_matched"].clip(upper_bound=attempts["n_pattern_rows"]).sum())
    return [
        unique(attempts, ["attempt_id"], t),
        at_least("pattern_rows_matched_ratio", t, matched / rows if rows else 1.0, 0.99, "warn"),
    ]


def account_daily_checks(daily: pl.DataFrame, silver: pl.DataFrame) -> list[CheckResult]:
    t = "gold/account_daily"
    flows = silver.filter(~pl.col("is_self_transfer"))
    return [
        unique(daily, ["account_id", "tx_date"], t),
        reconciles("out_count_matches_silver", t, int(daily["out_count"].sum()), flows.height),
        reconciles(
            "out_usd_matches_silver",
            t,
            float(daily["out_usd"].sum()),
            float(flows["amount_paid_usd"].sum()),
            rel_tol=1e-9,
        ),
    ]


def daily_kpis_checks(kpis: pl.DataFrame, silver: pl.DataFrame) -> list[CheckResult]:
    t = "gold/daily_kpis"
    return [
        unique(kpis, ["tx_date"], t),
        reconciles("tx_count_matches_silver", t, int(kpis["tx_count"].sum()), silver.height),
    ]


def tx_features_checks(features: pl.DataFrame, silver_rows: int) -> list[CheckResult]:
    t = "gold/tx_features"
    # Leakage guard: an account's very first event cannot have any history.
    first = features.filter(pl.col("snd_prior_events") == 0)
    lookahead = int(
        first.select((pl.col("snd_out_count_72h") + pl.col("snd_in_count_72h") > 0).sum()).item()
    )
    return [
        unique(features, ["tx_id"], t),
        reconciles("rows_match_silver", t, features.height, silver_rows),
        at_most("no_lookahead_on_first_payment", t, lookahead, 0),
    ]


def as_frame(results: Sequence[CheckResult], run_id: str) -> pl.DataFrame:
    return pl.DataFrame(
        [r.__dict__ for r in results],
        schema={
            "name": pl.String,
            "table": pl.String,
            "passed": pl.Boolean,
            "severity": pl.String,
            "observed": pl.Float64,
            "expectation": pl.String,
        },
    ).with_columns(pl.lit(run_id).alias("run_id"))
