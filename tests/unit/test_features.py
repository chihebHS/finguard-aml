"""Point-in-time correctness of features and business metrics."""

from datetime import date, datetime

import numpy as np
import polars as pl
import pytest

from finguard.features.transactions import build_features, feature_columns
from finguard.models.evaluation import budget_metrics, daily_budget_metrics, typology_recall


def _tx(rows: list[tuple[str, str, str, float, bool]]) -> pl.LazyFrame:
    """rows: (minute 'HH:MM', sender, receiver, usd, is_laundering)."""
    data = []
    for i, (hm, src, dst, usd, label) in enumerate(rows):
        h, m = map(int, hm.split(":"))
        data.append(
            {
                "tx_id": f"t{i}",
                "timestamp": datetime(2022, 9, 2, h, m),
                "tx_date": date(2022, 9, 2),
                "from_account_id": src,
                "to_account_id": dst,
                "from_bank": src.split(":")[0],
                "to_bank": dst.split(":")[0],
                "amount_paid": usd,
                "amount_paid_usd": usd,
                "payment_format": "ACH",
                "payment_currency": "US Dollar",
                "receiving_currency": "US Dollar",
                "is_cross_currency": False,
                "is_self_transfer": src == dst,
                "is_laundering": label,
                "typology": None,
            }
        )
    return pl.DataFrame(data).lazy()


@pytest.fixture
def features() -> pl.DataFrame:
    tx = _tx(
        [
            ("10:00", "1:A", "1:B", 100.0, False),  # t0
            ("10:00", "1:A", "1:C", 200.0, False),  # t1 same minute as t0
            ("10:30", "1:A", "1:B", 300.0, False),  # t2 repeat edge A->B
            ("11:00", "1:B", "1:A", 50.0, True),  # t3 reverse edge -> reciprocal
            ("12:00", "1:C", "2:D", 1000.0, True),  # t4 C received 200 at 10:00
        ]
    )
    return build_features(tx).collect().sort("tx_id")


def row(df: pl.DataFrame, tx_id: str) -> dict[str, object]:
    return df.filter(pl.col("tx_id") == tx_id).row(0, named=True)


def test_first_payment_has_no_history(features: pl.DataFrame) -> None:
    t0 = row(features, "t0")
    assert t0["snd_prior_events"] == 0
    assert t0["snd_out_count_24h"] == 0
    assert t0["is_new_edge"] is True


def test_same_minute_events_are_not_visible(features: pl.DataFrame) -> None:
    # t0 and t1 happen at 10:00; neither may see the other.
    assert row(features, "t1")["snd_out_count_24h"] == 0


def test_windows_count_only_the_past(features: pl.DataFrame) -> None:
    t2 = row(features, "t2")
    assert t2["snd_out_count_1h"] == 2  # t0 and t1
    assert t2["snd_out_usd_1h"] == pytest.approx(300.0)
    assert t2["edge_prior_count"] == 1
    assert t2["is_new_edge"] is False
    assert t2["snd_new_out_edges_24h"] == 2  # A->B and A->C were new


def test_reciprocal_and_passthrough(features: pl.DataFrame) -> None:
    assert row(features, "t3")["is_reciprocal_edge"] is True
    t4 = row(features, "t4")
    assert t4["snd_in_usd_24h"] == pytest.approx(200.0)
    assert t4["snd_passthrough_24h"] == pytest.approx(200.0 / 1001.0)
    assert t4["is_same_bank"] is False


def test_no_label_or_date_in_features(features: pl.DataFrame) -> None:
    cols = feature_columns(features.schema)
    assert not {"is_laundering", "typology", "tx_date", "timestamp", "tx_id"} & set(cols)


def test_budget_metrics() -> None:
    y = np.array([1, 0, 0, 1, 0, 0, 0, 0, 0, 0])
    scores = np.array([0.9, 0.8, 0.1, 0.2, 0, 0, 0, 0, 0, 0])
    m = budget_metrics(y, scores, budgets=(0.2,))
    assert m["alerts_at_20pct"] == 2
    assert m["recall_at_20pct"] == 0.5
    assert m["precision_at_20pct"] == 0.5


def test_typology_recall() -> None:
    y = np.array([1, 1, 0, 1])
    scores = np.array([0.9, 0.1, 0.5, 0.8])
    typ = pl.Series(["CYCLE", "CYCLE", None, None])
    out = typology_recall(typ, y, scores, budget=0.5)
    rec = dict(zip(out["typology"], out["recall"], strict=True))
    assert rec == {"CYCLE": 0.5, "UNLABELLED": 1.0}


def test_daily_budget_alerts_each_day_separately() -> None:
    # Day 2 has much higher scores; a global top-k would only alert day 2.
    dates = pl.Series([date(2022, 9, 1)] * 4 + [date(2022, 9, 2)] * 4)
    y = np.array([1, 0, 0, 0, 1, 0, 0, 0])
    scores = np.array([0.3, 0.1, 0.1, 0.1, 0.9, 0.8, 0.8, 0.8])
    m = daily_budget_metrics(dates, y, scores, budget=0.25)
    assert m["daily_recall_at_25pct"] == 1.0
    assert m["daily_precision_at_25pct"] == 1.0
