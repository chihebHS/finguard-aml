"""Pipeline steps: read Delta inputs, transform, write, check quality, emit lineage.

Each step is a full refresh of one table (idempotent, simple to reason about at 5M
rows; MERGE-based incremental loads are a later optimisation). The same functions
back the ``finguard run-pipeline`` command and the Dagster assets.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

import polars as pl

from finguard.common.config import Settings
from finguard.common.lake import Layer, scan_table, table_exists, table_uri, write_table
from finguard.features.transactions import build_features
from finguard.ingestion.patterns import PATTERNS
from finguard.monitoring.lineage import Lineage
from finguard.processing import gold, silver
from finguard.quality import checks as dq

DQ_RESULTS = "_dq_results"


class DataQualityError(Exception):
    pass


@dataclass
class StepResult:
    layer: Layer
    table: str
    uri: str
    rows: int
    checks: list[dq.CheckResult] = field(default_factory=list)

    @property
    def blocking_failures(self) -> list[dq.CheckResult]:
        return [c for c in self.checks if not c.passed and c.severity == "error"]


def _finish(
    settings: Settings,
    layer: Layer,
    table: str,
    df: pl.DataFrame,
    checks: list[dq.CheckResult],
    partition_by: list[str] | None = None,
) -> StepResult:
    write_table(settings, df, layer, table, mode="overwrite", partition_by=partition_by)
    write_table(settings, dq.as_frame(checks, uuid.uuid4().hex), "gold", DQ_RESULTS)
    return StepResult(layer, table, table_uri(settings, layer, table), df.height, checks)


def silver_fx_rates(settings: Settings) -> StepResult:
    with Lineage(settings).run(
        "silver_fx_rates", inputs=[("bronze", "transactions")], outputs=[("silver", "fx_rates")]
    ) as run:
        bronze = scan_table(settings, "bronze", "transactions")
        fx = silver.derive_fx_rates(bronze)
        used = bronze.select(
            pl.concat([pl.col("payment_currency"), pl.col("receiving_currency")]).unique()
        ).collect()
        checks = dq.fx_rates_checks(fx, set(used.to_series()))
        run.record(("silver", "fx_rates"), fx, checks)
        return _finish(settings, "silver", "fx_rates", fx, checks)


def silver_transactions(settings: Settings) -> StepResult:
    has_patterns = table_exists(settings, "bronze", PATTERNS)
    inputs = [("bronze", "transactions"), ("silver", "fx_rates")]
    if has_patterns:
        inputs.append(("bronze", PATTERNS))
    with Lineage(settings).run(
        "silver_transactions", inputs=inputs, outputs=[("silver", "transactions")]
    ) as run:
        bronze = scan_table(settings, "bronze", "transactions")
        fx = scan_table(settings, "silver", "fx_rates").collect()
        patterns = scan_table(settings, "bronze", PATTERNS) if has_patterns else None
        df = silver.conform_transactions(bronze, fx, patterns).collect()

        expected = (
            bronze.unique(subset="_tx_id")
            .select(pl.len().alias("n"), pl.col("is_laundering").sum().alias("l"))
            .collect()
            .row(0, named=True)
        )
        checks = dq.silver_transactions_checks(df, expected["n"], expected["l"])
        run.record(("silver", "transactions"), df, checks)
        return _finish(settings, "silver", "transactions", df, checks, partition_by=["tx_date"])


def silver_accounts(settings: Settings) -> StepResult:
    with Lineage(settings).run(
        "silver_accounts", inputs=[("silver", "transactions")], outputs=[("silver", "accounts")]
    ) as run:
        tx = scan_table(settings, "silver", "transactions")
        df = silver.derive_accounts(tx).collect()
        checks = dq.accounts_checks(df, tx.select("from_account_id", "to_account_id").collect())
        run.record(("silver", "accounts"), df, checks)
        return _finish(settings, "silver", "accounts", df, checks)


def silver_laundering_attempts(settings: Settings) -> StepResult:
    with Lineage(settings).run(
        "silver_laundering_attempts",
        inputs=[("bronze", PATTERNS), ("silver", "transactions")],
        outputs=[("silver", "laundering_attempts")],
    ) as run:
        df = silver.derive_attempts(
            scan_table(settings, "bronze", PATTERNS), scan_table(settings, "silver", "transactions")
        )
        checks = dq.attempts_checks(df)
        run.record(("silver", "laundering_attempts"), df, checks)
        return _finish(settings, "silver", "laundering_attempts", df, checks)


def gold_account_daily(settings: Settings) -> StepResult:
    with Lineage(settings).run(
        "gold_account_daily",
        inputs=[("silver", "transactions")],
        outputs=[("gold", "account_daily")],
    ) as run:
        tx = scan_table(settings, "silver", "transactions")
        df = gold.account_daily(tx).collect()
        checks = dq.account_daily_checks(
            df, tx.select("is_self_transfer", "amount_paid_usd").collect()
        )
        run.record(("gold", "account_daily"), df, checks)
        return _finish(settings, "gold", "account_daily", df, checks, partition_by=["tx_date"])


def gold_daily_kpis(settings: Settings) -> StepResult:
    with Lineage(settings).run(
        "gold_daily_kpis", inputs=[("silver", "transactions")], outputs=[("gold", "daily_kpis")]
    ) as run:
        tx = scan_table(settings, "silver", "transactions")
        df = gold.daily_kpis(tx).collect()
        checks = dq.daily_kpis_checks(df, tx.select("tx_id").collect())
        run.record(("gold", "daily_kpis"), df, checks)
        return _finish(settings, "gold", "daily_kpis", df, checks)


def gold_tx_features(settings: Settings) -> StepResult:
    with Lineage(settings).run(
        "gold_tx_features", inputs=[("silver", "transactions")], outputs=[("gold", "tx_features")]
    ) as run:
        tx = scan_table(settings, "silver", "transactions")
        df = build_features(tx).collect()
        checks = dq.tx_features_checks(df, tx.select(pl.len()).collect().item())
        run.record(("gold", "tx_features"), df, checks)
        return _finish(settings, "gold", "tx_features", df, checks, partition_by=["tx_date"])


# Execution order (dependencies are respected by position).
STEPS: dict[str, Callable[[Settings], StepResult]] = {
    "silver_fx_rates": silver_fx_rates,
    "silver_transactions": silver_transactions,
    "silver_accounts": silver_accounts,
    "silver_laundering_attempts": silver_laundering_attempts,
    "gold_account_daily": gold_account_daily,
    "gold_daily_kpis": gold_daily_kpis,
    "gold_tx_features": gold_tx_features,
}

# Check names per step, declared up front for Dagster asset check specs.
CHECK_NAMES: dict[str, list[str]] = {
    "silver_fx_rates": ["all_currencies_covered", "rates_positive", "rate_spread"],
    "silver_transactions": [
        "unique_tx_id",
        "not_null",
        "amounts_non_negative",
        "rows_match_bronze_unique_ids",
        "laundering_labels_preserved",
    ],
    "silver_accounts": ["unique_account_id", "covers_all_transaction_accounts"],
    "silver_laundering_attempts": ["unique_attempt_id", "pattern_rows_matched_ratio"],
    "gold_account_daily": [
        "unique_account_id_tx_date",
        "out_count_matches_silver",
        "out_usd_matches_silver",
    ],
    "gold_daily_kpis": ["unique_tx_date", "tx_count_matches_silver"],
    "gold_tx_features": [
        "unique_tx_id",
        "rows_match_silver",
        "no_lookahead_on_first_payment",
    ],
}
# Checks reported as warnings; every other check blocks downstream steps when it fails.
WARN_CHECKS = {"rate_spread", "pattern_rows_matched_ratio"}


def run_all(
    settings: Settings, on_step: Callable[[str, StepResult], None] | None = None
) -> list[StepResult]:
    """Run every step in order; stop at the first blocking data quality failure."""
    has_patterns = table_exists(settings, "bronze", PATTERNS)
    results = []
    for name, step in STEPS.items():
        if name == "silver_laundering_attempts" and not has_patterns:
            continue
        result = step(settings)
        results.append(result)
        if on_step:
            on_step(name, result)
        if result.blocking_failures:
            raise DataQualityError(f"{name}: {[c.name for c in result.blocking_failures]} failed")
    return results
