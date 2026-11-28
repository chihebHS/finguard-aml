"""Bronze -> Silver -> Gold on the emulator stack, through the CLI steps and Dagster."""

from pathlib import Path

import dagster as dg
import polars as pl
import pytest

from finguard.common.config import Settings
from finguard.common.lake import read_table
from finguard.ingestion.batch import ingest_file
from finguard.ingestion.patterns import ingest_patterns
from finguard.ingestion.sample import patterns_path, write_sample
from finguard.processing.pipeline import DQ_RESULTS, run_all

pytestmark = pytest.mark.integration


def test_run_all_builds_every_table(settings: Settings, tmp_path: Path) -> None:
    path = write_sample(tmp_path / "pipe_Trans.csv", rows=4_000, seed=21, corrupt_rate=0.002)
    ingest_file(settings, path)
    ingest_patterns(settings, patterns_path(path))

    results = {f"{r.layer}/{r.table}": r for r in run_all(settings)}

    assert set(results) == {
        "silver/fx_rates",
        "silver/transactions",
        "silver/accounts",
        "silver/laundering_attempts",
        "gold/account_daily",
        "gold/daily_kpis",
        "gold/tx_features",
    }
    assert not any(r.blocking_failures for r in results.values())
    silver_tx = read_table(settings, "silver", "transactions")
    assert silver_tx.height == results["silver/transactions"].rows
    assert silver_tx["typology"].drop_nulls().len() > 0
    dq_results = read_table(settings, "gold", DQ_RESULTS)
    assert dq_results.filter(pl.col("severity") == "error")["passed"].all()


def test_dagster_materializes_all_assets(settings: Settings, tmp_path: Path) -> None:
    from finguard.orchestration.definitions import (
        FinguardResource,
        bronze_laundering_patterns,
        bronze_transactions,
        step_assets,
    )

    path = write_sample(tmp_path / "dag_Trans.csv", rows=2_000, seed=22)
    result = dg.materialize(
        [bronze_transactions, bronze_laundering_patterns, *step_assets],
        resources={"finguard": FinguardResource(lake_prefix=settings.storage.lake_prefix)},
        run_config={
            "ops": {
                "bronze_transactions": {"config": {"path": str(path)}},
                "bronze_laundering_patterns": {"config": {"path": str(patterns_path(path))}},
            }
        },
    )
    assert result.success
    checks = result.get_asset_check_evaluations()
    assert checks
    assert all(c.passed for c in checks if c.severity == dg.AssetCheckSeverity.ERROR)
    assert read_table(settings, "gold", "daily_kpis").height > 0


def test_training_registers_a_champion(settings: Settings, tmp_path: Path) -> None:
    from finguard.common.config import MlSettings
    from finguard.models.train import train

    path = write_sample(tmp_path / "ml_Trans.csv", rows=30_000, seed=23)
    ingest_file(settings, path)
    ingest_patterns(settings, patterns_path(path))
    run_all(settings)

    db = (tmp_path / "mlflow.db").as_posix()
    s = settings.model_copy(update={"ml": MlSettings(tracking_uri=f"sqlite:///{db}")})
    first = train(s)
    assert first.promoted and first.model_version == "1"
    assert 0 < first.metrics["test_pr_auc"] <= 1
    assert "test_daily_recall_at_0.5pct" in first.metrics
    assert first.importance.height > 0

    second = train(s)  # same data and seed: not strictly better, stays challenger
    assert second.model_version == "2"
    assert not second.promoted
