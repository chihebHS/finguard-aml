"""Daily scoring: every transaction gets a score, the top of each day becomes an alert.

The alert policy is a **daily budget** (default 0.5 % of the day's transactions), the
capacity of the analyst team, rather than a fixed score threshold: the model card shows
that a fixed threshold alerted 10x the budget on a drifted day. Each alert carries its
top SHAP reasons and is published on the ``alerts`` Kafka topic (the alert queue the
SAR copilot consumes in phase 5).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime

import polars as pl
from confluent_kafka import Producer

from finguard.common.config import Settings
from finguard.common.lake import replace_where, scan_table
from finguard.common.streaming import kafka_config
from finguard.serving.model import ScoringModel

SCORES = "scores"
ALERTS = "alerts"
CONTEXT = [
    "tx_id",
    "tx_date",
    "timestamp",
    "from_account_id",
    "to_account_id",
    "amount_paid_usd",
    "payment_format",
    "payment_currency",
    "receiving_currency",
]


@dataclass
class DayScoring:
    day: date
    transactions: int
    alerts: int
    min_alert_score: float
    fixed_threshold_alert_rate: float | None
    model_version: str


def alerts_for_budget(n: int, budget: float) -> int:
    return max(math.floor(n * budget), 1) if n else 0


def score_day(
    settings: Settings,
    day: date,
    model: ScoringModel | None = None,
    publish: bool = True,
) -> DayScoring:
    model = model or ScoringModel.load(settings)
    features = (
        scan_table(settings, "gold", "tx_features").filter(pl.col("tx_date") == day).collect()
    )
    if features.is_empty():
        raise ValueError(f"no features for {day}")

    frame = model.frame(features)
    scores = model.predict(frame)
    n_alerts = alerts_for_budget(features.height, settings.serving.alert_budget)
    now = datetime.now(UTC)

    scored = (
        features.select(CONTEXT)
        .with_columns(
            pl.Series("score", scores),
            pl.lit(model.version).alias("model_version"),
            pl.lit(now).cast(pl.Datetime("us", "UTC")).alias("scored_at"),
        )
        .with_columns(pl.col("score").rank("ordinal", descending=True).cast(pl.Int64).alias("rank"))
    )

    alert_idx = scored.with_row_index("_i").filter(pl.col("rank") <= n_alerts)["_i"].to_list()
    reasons = model.reasons(frame.iloc[alert_idx])
    alerts = (
        scored[alert_idx]
        .with_columns(
            pl.concat_str([pl.lit("ALT-"), pl.col("tx_id")]).alias("alert_id"),
            pl.Series("reasons", [json.dumps(r) for r in reasons], dtype=pl.String),
            pl.lit(settings.serving.alert_budget).alias("alert_budget"),
        )
        .sort("rank")
    )

    predicate = f"tx_date = '{day.isoformat()}'"
    replace_where(settings, scored, "gold", SCORES, predicate, partition_by=["tx_date"])
    replace_where(settings, alerts, "gold", ALERTS, predicate, partition_by=["tx_date"])
    if publish:
        publish_alerts(settings, alerts)

    return DayScoring(
        day=day,
        transactions=features.height,
        alerts=alerts.height,
        min_alert_score=float(alerts["score"].min() or 0),  # type: ignore[arg-type]
        fixed_threshold_alert_rate=(
            float((scores >= model.threshold).mean()) if model.threshold is not None else None
        ),
        model_version=model.version,
    )


def publish_alerts(settings: Settings, alerts: pl.DataFrame) -> int:
    producer = Producer(kafka_config(settings, "finguard-alerts"))
    topic = settings.streaming.alerts_topic
    for row in alerts.iter_rows(named=True):
        payload = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}
        payload["reasons"] = json.loads(row["reasons"])
        producer.produce(topic, key=row["from_account_id"], value=json.dumps(payload))
        producer.poll(0)
    if producer.flush(30) > 0:
        raise RuntimeError("alerts not delivered within 30s")
    return alerts.height


def scored_days(settings: Settings) -> list[date]:
    days = scan_table(settings, "gold", "tx_features").select("tx_date").unique().collect()
    return sorted(days["tx_date"].to_list())
