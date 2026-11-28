"""Silver / Gold transformations and quality suites on an in-memory sample."""

from pathlib import Path

import polars as pl
import pytest

from finguard.ingestion.bronze import with_metadata
from finguard.ingestion.patterns import parse_patterns
from finguard.ingestion.sample import USD_PER_UNIT, patterns_path, write_sample
from finguard.processing import gold, silver
from finguard.quality import checks as dq
from finguard.quality.contract import DataContract, validate

CONTRACT = DataContract.named("transactions_raw")


@pytest.fixture(scope="module")
def sample(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_sample(tmp_path_factory.mktemp("s") / "unit_Trans.csv", rows=6_000, seed=11)


@pytest.fixture(scope="module")
def bronze(sample: Path) -> pl.DataFrame:
    raw = pl.read_csv(
        sample, has_header=False, skip_rows=1, schema=CONTRACT.string_schema
    ).with_row_index("_source_seq", offset=1)
    raw = raw.with_columns(pl.lit("unit_Trans").alias("_source"))
    df = with_metadata(raw, batch_id="b1", channel="batch", contract=CONTRACT)
    valid = validate(df, CONTRACT).valid
    # Simulate an at-least-once replay of the first 100 rows through the stream channel.
    replay = with_metadata(raw.head(100), batch_id="s1", channel="stream", contract=CONTRACT).pipe(
        lambda d: validate(d, CONTRACT).valid
    )
    return pl.concat([valid, replay]).with_columns(pl.col("timestamp").dt.date().alias("tx_date"))


@pytest.fixture(scope="module")
def patterns(sample: Path) -> pl.DataFrame:
    return validate(parse_patterns(patterns_path(sample), CONTRACT), CONTRACT).valid


@pytest.fixture(scope="module")
def fx(bronze: pl.DataFrame) -> pl.DataFrame:
    return silver.derive_fx_rates(bronze.lazy())


@pytest.fixture(scope="module")
def silver_tx(bronze: pl.DataFrame, fx: pl.DataFrame, patterns: pl.DataFrame) -> pl.DataFrame:
    return silver.conform_transactions(bronze.lazy(), fx, patterns.lazy()).collect()


def test_fx_rates_recover_generator_rates(fx: pl.DataFrame) -> None:
    rates = dict(zip(fx["currency"], fx["usd_per_unit"], strict=True))
    for currency, expected in USD_PER_UNIT.items():
        assert rates[currency] == pytest.approx(expected, rel=0.01)


def test_silver_deduplicates_replays(bronze: pl.DataFrame, silver_tx: pl.DataFrame) -> None:
    assert bronze.height == 6_100
    assert silver_tx.height == 6_000
    assert silver_tx["tx_id"].n_unique() == 6_000
    # latest delivery wins: replayed rows now come from the stream channel
    assert (silver_tx["source_channel"] == "stream").sum() == 100


def test_silver_enrichment(silver_tx: pl.DataFrame) -> None:
    assert silver_tx["amount_paid_usd"].null_count() == 0
    assert silver_tx["is_self_transfer"].any()
    assert silver_tx["is_cross_currency"].any()
    assert set(silver_tx["typology"].drop_nulls()) <= {"FAN-OUT", "CYCLE"}
    assert silver_tx.filter(pl.col("typology").is_not_null())["is_laundering"].all()


def test_silver_quality_suite_passes(bronze: pl.DataFrame, silver_tx: pl.DataFrame) -> None:
    unique = bronze.unique(subset="_tx_id")
    results = dq.silver_transactions_checks(
        silver_tx, unique.height, int(unique["is_laundering"].sum())
    )
    assert all(r.passed for r in results), [r for r in results if not r.passed]


def test_reconciliation_detects_lost_rows(silver_tx: pl.DataFrame) -> None:
    results = dq.silver_transactions_checks(silver_tx.head(10), 6_000, 0)
    failed = {r.name for r in results if not r.passed}
    assert "rows_match_bronze_unique_ids" in failed


def test_attempts_fully_matched(patterns: pl.DataFrame, silver_tx: pl.DataFrame) -> None:
    attempts = silver.derive_attempts(patterns.lazy(), silver_tx.lazy())
    assert attempts.height > 0
    assert attempts["match_rate"].min() == 1.0
    assert all(r.passed for r in dq.attempts_checks(attempts))


def test_accounts_dimension(silver_tx: pl.DataFrame) -> None:
    accounts = silver.derive_accounts(silver_tx.lazy()).collect()
    assert all(r.passed for r in dq.accounts_checks(accounts, silver_tx))
    assert accounts["account_id"].str.contains(":").all()


def test_gold_reconciles_with_silver(silver_tx: pl.DataFrame) -> None:
    daily = gold.account_daily(silver_tx.lazy()).collect()
    kpis = gold.daily_kpis(silver_tx.lazy()).collect()
    assert all(r.passed for r in dq.account_daily_checks(daily, silver_tx))
    assert all(r.passed for r in dq.daily_kpis_checks(kpis, silver_tx))
    assert (daily["self_transfer_count"] > 0).any()


def test_dagster_definitions_load() -> None:
    from finguard.orchestration.definitions import defs
    from finguard.processing.pipeline import CHECK_NAMES, STEPS

    graph = defs.resolve_asset_graph()
    keys = {k.to_user_string() for k in graph.get_all_asset_keys()}
    assert keys == {
        "bronze_transactions",
        "bronze_laundering_patterns",
        *STEPS,
        "aml_scoring_model",
        "daily_alerts",
        "daily_drift_report",
    }
    checks = {c.name for c in graph.asset_check_keys}
    assert checks == {name for names in CHECK_NAMES.values() for name in names} | {
        "score_distribution_stable"
    }
