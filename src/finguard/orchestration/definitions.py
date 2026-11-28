"""Dagster definitions: one software-defined asset per Delta table.

    uv run dagster dev -m finguard.orchestration.definitions     # UI on http://localhost:3000

Assets wrap the same step functions as ``finguard run-pipeline``. Every data quality
check becomes a Dagster asset check; error-level checks are blocking, so a failed
reconciliation stops downstream tables from being rebuilt on bad data.
"""

from collections.abc import Callable
from datetime import date

import dagster as dg

from finguard.common.config import Settings, get_settings
from finguard.ingestion.batch import ingest_file
from finguard.ingestion.patterns import ingest_patterns
from finguard.processing.pipeline import CHECK_NAMES, STEPS, WARN_CHECKS

KINDS = {"python", "polars", "delta"}


class FinguardResource(dg.ConfigurableResource):  # type: ignore[type-arg]
    """Platform settings; ``lake_prefix`` isolates tables (used by tests)."""

    lake_prefix: str = ""

    def settings(self) -> Settings:
        settings = get_settings()
        if self.lake_prefix:
            storage = settings.storage.model_copy(update={"lake_prefix": self.lake_prefix})
            settings = settings.model_copy(update={"storage": storage})
        return settings


class TransactionsFile(dg.Config):
    path: str = "data/raw/HI-Small_Trans.csv"
    force: bool = False


class PatternsFile(dg.Config):
    path: str = "data/raw/HI-Small_Patterns.txt"


@dg.asset(group_name="bronze", kinds=KINDS)
def bronze_transactions(
    config: TransactionsFile, finguard: FinguardResource
) -> dg.MaterializeResult:  # type: ignore[type-arg]
    """Raw transactions validated against the ODCS contract (idempotent per file)."""
    r = ingest_file(finguard.settings(), config.path, force=config.force)
    return dg.MaterializeResult(
        metadata={
            "status": r.status,
            "batch_id": r.batch_id,
            "rows_valid": r.rows_valid,
            "rows_quarantined": r.rows_quarantined,
        }
    )


@dg.asset(group_name="bronze", kinds=KINDS)
def bronze_laundering_patterns(
    config: PatternsFile, finguard: FinguardResource
) -> dg.MaterializeResult:  # type: ignore[type-arg]
    """Ground-truth laundering attempts (typology per transaction)."""
    df = ingest_patterns(finguard.settings(), config.path)
    return dg.MaterializeResult(
        metadata={"rows": df.height, "attempts": df["attempt_id"].n_unique()}
    )


DEPS: dict[str, list[str]] = {
    "silver_fx_rates": ["bronze_transactions"],
    "silver_transactions": [
        "bronze_transactions",
        "silver_fx_rates",
        "bronze_laundering_patterns",
    ],
    "silver_accounts": ["silver_transactions"],
    "silver_laundering_attempts": ["bronze_laundering_patterns", "silver_transactions"],
    "gold_account_daily": ["silver_transactions"],
    "gold_daily_kpis": ["silver_transactions"],
    "gold_tx_features": ["silver_transactions"],
}


def _step_asset(name: str) -> dg.AssetsDefinition:
    step = STEPS[name]
    specs = [
        dg.AssetCheckSpec(check, asset=name, blocking=check not in WARN_CHECKS)
        for check in CHECK_NAMES[name]
    ]

    @dg.asset(
        name=name,
        group_name=name.split("_")[0],
        deps=DEPS[name],
        kinds=KINDS,
        check_specs=specs,
        description=(step.__doc__ or name.replace("_", " ")).strip(),
    )
    def _asset(finguard: FinguardResource) -> dg.MaterializeResult:  # type: ignore[type-arg]
        r = step(finguard.settings())
        return dg.MaterializeResult(
            metadata={"rows": r.rows, "uri": dg.MetadataValue.text(r.uri)},
            check_results=[
                dg.AssetCheckResult(
                    check_name=c.name,
                    passed=c.passed,
                    severity=dg.AssetCheckSeverity.WARN
                    if c.severity == "warn"
                    else dg.AssetCheckSeverity.ERROR,
                    metadata={"observed": c.observed, "expectation": c.expectation},
                )
                for c in r.checks
            ],
        )

    return _asset


step_assets: list[dg.AssetsDefinition] = [_step_asset(name) for name in STEPS]
all_assets: list[dg.AssetsDefinition | Callable[..., object]] = [
    bronze_transactions,
    bronze_laundering_patterns,
    *step_assets,
]


@dg.asset(group_name="ml", deps=["gold_tx_features"], kinds={"python", "lightgbm", "mlflow"})
def aml_scoring_model(finguard: FinguardResource) -> dg.MaterializeResult:  # type: ignore[type-arg]
    """LightGBM transaction scoring model, tracked and registered in MLflow."""
    from finguard.models.train import train

    r = train(finguard.settings())
    keys = (
        "test_pr_auc",
        "test_recall_at_0.5pct",
        "test_precision_at_0.5pct",
        "baseline_test_pr_auc",
    )
    return dg.MaterializeResult(
        metadata={
            "run_id": r.run_id,
            "model_version": r.model_version,
            "promoted_to_champion": r.promoted,
            **{k: round(r.metrics[k], 4) for k in keys},
        }
    )


all_assets.append(aml_scoring_model)

# --- daily scoring and monitoring (partitioned by business day) -----------------------
# The dataset's scorable days; in production this would be an open-ended daily partition.
days = dg.DailyPartitionsDefinition(start_date="2022-09-02", end_date="2022-09-11")


@dg.asset(
    partitions_def=days,
    group_name="serving",
    deps=["aml_scoring_model", "gold_tx_features"],
    kinds={"python", "lightgbm", "kafka"},
)
def daily_alerts(
    context: dg.AssetExecutionContext, finguard: FinguardResource
) -> dg.MaterializeResult:  # type: ignore[type-arg]
    """Score the day with the champion model; the top 0.5 % become alerts (Kafka)."""
    from finguard.serving.scoring import score_day

    r = score_day(finguard.settings(), date.fromisoformat(context.partition_key))
    return dg.MaterializeResult(
        metadata={
            "transactions": r.transactions,
            "alerts": r.alerts,
            "model_version": r.model_version,
            "fixed_threshold_alert_rate": r.fixed_threshold_alert_rate,
        }
    )


@dg.asset(
    partitions_def=days,
    group_name="monitoring",
    deps=["daily_alerts"],
    kinds={"python", "polars"},
    check_specs=[dg.AssetCheckSpec("score_distribution_stable", asset="daily_drift_report")],
)
def daily_drift_report(
    context: dg.AssetExecutionContext, finguard: FinguardResource
) -> dg.MaterializeResult:  # type: ignore[type-arg]
    """Feature and score drift (PSI), score tail rate, alert precision."""
    from finguard.monitoring.drift import monitor_day
    from finguard.serving.model import ScoringModel

    settings = finguard.settings()
    m = monitor_day(
        settings, date.fromisoformat(context.partition_key), ScoringModel.load(settings).features
    )
    return dg.MaterializeResult(
        metadata={
            "status": m.status,
            "score_psi": round(m.score_psi, 4),
            "tail_rate": round(m.tail_rate, 4),
            "alert_precision": m.alert_precision,
        },
        check_results=[
            dg.AssetCheckResult(
                check_name="score_distribution_stable",
                passed=m.status != "alert",
                severity=dg.AssetCheckSeverity.WARN,
                metadata={"tail_rate": m.tail_rate, "score_psi": m.score_psi},
            )
        ],
    )


all_assets.extend([daily_alerts, daily_drift_report])

partitioned = dg.AssetSelection.assets(daily_alerts, daily_drift_report)
build_job = dg.define_asset_job("finguard_build", selection=dg.AssetSelection.all() - partitioned)
scoring_job = dg.define_asset_job("finguard_daily_scoring", selection=partitioned)

defs = dg.Definitions(
    assets=all_assets,  # type: ignore[arg-type]
    resources={"finguard": FinguardResource()},
    jobs=[build_job, scoring_job],
    schedules=[
        dg.ScheduleDefinition(job=build_job, cron_schedule="0 2 * * *"),
        dg.build_schedule_from_partitioned_job(scoring_job, hour_of_day=4),
    ],
)
