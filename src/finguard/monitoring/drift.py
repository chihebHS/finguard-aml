"""Daily model monitoring: data drift, score drift and alert outcomes.

PSI (Population Stability Index) compares a day's distribution with a reference
window. It is the standard metric of bank model-validation teams: < 0.1 stable,
0.1-0.25 moderate shift, > 0.25 significant shift. It is computed for every model
feature and for the model score. Alert precision is measured from analyst outcomes.
In this synthetic dataset the ground-truth label stands in for those outcomes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime

import numpy as np
import polars as pl

from finguard.common.config import Settings
from finguard.common.lake import replace_where, scan_table, table_exists
from finguard.features.transactions import CATEGORICAL
from finguard.serving.scoring import ALERTS, SCORES

REFERENCE = (date(2022, 9, 2), date(2022, 9, 8))  # train + validation window
REFERENCE_SAMPLE = 300_000
EPS = 1e-4
# Features that drift by construction (calendar, ever-growing history): reported, but
# they never raise the status.
EXPECTED_DRIFT = (
    "weekday",
    "snd_age_min",
    "rcv_age_min",
    "snd_prior_events",
    "rcv_prior_events",
    "edge_prior_count",
    # new counterparties depend on how much history exists (everything is new on day 1)
    *(
        f"{side}_new_{d}_edges_{w}"
        for side in ("snd", "rcv")
        for d in ("in", "out")
        for w in ("1h", "24h", "72h")
    ),
)
# Score bins: most scores are ~0, the decisions happen in the top 1 %.
SCORE_QUANTILES = (0.5, 0.75, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999)
TAIL_QUANTILE = 0.995
FEATURE_DRIFT = "feature_drift"
MONITORING = "monitoring_daily"


def psi_status(psi: float) -> str:
    return "stable" if psi < 0.1 else "moderate" if psi < 0.25 else "significant"


def _psi(ref_share: np.ndarray, cur_share: np.ndarray) -> float:
    ref_share = np.clip(ref_share, EPS, None)
    cur_share = np.clip(cur_share, EPS, None)
    return float(np.sum((cur_share - ref_share) * np.log(cur_share / ref_share)))


def psi_numeric(
    reference: np.ndarray,
    current: np.ndarray,
    bins: int = 10,
    quantiles: tuple[float, ...] | None = None,
) -> float:
    """Quantile bins from the reference; missing values form their own bin."""
    ref, cur = reference.astype(float), current.astype(float)
    ref_nan, cur_nan = np.isnan(ref), np.isnan(cur)
    ref_ok, cur_ok = ref[~ref_nan], cur[~cur_nan]
    if ref_ok.size == 0:
        return 0.0
    qs = np.array(quantiles) if quantiles else np.linspace(0, 1, bins + 1)[1:-1]
    edges = np.unique(np.quantile(ref_ok, qs))
    edges = np.concatenate([[-np.inf], edges, [np.inf]])
    ref_counts = np.append(np.histogram(ref_ok, edges)[0], ref_nan.sum())
    cur_counts = np.append(np.histogram(cur_ok, edges)[0], cur_nan.sum())
    return _psi(ref_counts / ref.size, cur_counts / max(cur.size, 1))


def psi_categorical(reference: pl.Series, current: pl.Series) -> float:
    ref = reference.cast(pl.String).fill_null("<null>").value_counts(normalize=True)
    cur = current.cast(pl.String).fill_null("<null>").value_counts(normalize=True)
    name = reference.name
    joined = ref.join(cur, on=name, how="full", coalesce=True, suffix="_cur").fill_null(0.0)
    return _psi(joined["proportion"].to_numpy(), joined["proportion_cur"].to_numpy())


def feature_drift(
    reference: pl.DataFrame, current: pl.DataFrame, features: list[str]
) -> pl.DataFrame:
    rows = []
    for f in features:
        if f in CATEGORICAL:
            value = psi_categorical(reference[f], current[f])
        else:
            value = psi_numeric(
                reference[f].cast(pl.Float64).fill_null(np.nan).to_numpy(),
                current[f].cast(pl.Float64).fill_null(np.nan).to_numpy(),
            )
        rows.append(
            {
                "feature": f,
                "psi": value,
                "status": psi_status(value),
                "expected_drift": f in EXPECTED_DRIFT,
            }
        )
    return pl.DataFrame(rows).sort("psi", descending=True)


@dataclass
class DayMonitoring:
    day: date
    status: str
    score_psi: float
    tail_rate: float
    drifted_features: int
    top_features: list[dict[str, object]]
    alerts: int
    alert_precision: float | None
    recall: float | None


def monitor_day(
    settings: Settings,
    day: date,
    features: list[str],
    reference: tuple[date, date] = REFERENCE,
) -> DayMonitoring:
    tx = scan_table(settings, "gold", "tx_features")
    ref = tx.filter(pl.col("tx_date").is_between(*reference)).select(features).collect()
    ref = ref.sample(min(REFERENCE_SAMPLE, ref.height), seed=42)
    cur = (
        tx.filter(pl.col("tx_date") == day).select([*features, "tx_id", "is_laundering"]).collect()
    )
    drift = feature_drift(ref, cur, features)

    scores = scan_table(settings, "gold", SCORES)
    ref_scores = scores.filter(pl.col("tx_date").is_between(*reference)).select("score").collect()
    cur_scores = scores.filter(pl.col("tx_date") == day).select("tx_id", "score").collect()
    ref_s, cur_s = ref_scores["score"].to_numpy(), cur_scores["score"].to_numpy()
    score_psi = psi_numeric(ref_s, cur_s, quantiles=SCORE_QUANTILES)
    # share of today's scores above the reference 99.5th percentile (0.5 % expected)
    tail_rate = float((cur_s >= np.quantile(ref_s, TAIL_QUANTILE)).mean())
    expected_tail = 1 - TAIL_QUANTILE

    alerts = scan_table(settings, "gold", ALERTS).filter(pl.col("tx_date") == day).collect()
    outcomes = alerts.join(cur.select("tx_id", "is_laundering"), on="tx_id", how="left")
    positives = int(cur["is_laundering"].sum())
    caught = int(outcomes["is_laundering"].sum())
    precision = caught / alerts.height if alerts.height else None
    recall = caught / positives if positives else None

    significant = drift.filter((pl.col("status") == "significant") & ~pl.col("expected_drift"))
    score_status = psi_status(score_psi)
    status = (
        "alert"
        if score_status == "significant" or tail_rate > 3 * expected_tail
        else "watch"
        if score_status == "moderate" or tail_rate > 1.5 * expected_tail or significant.height
        else "ok"
    )
    top = drift.filter(~pl.col("expected_drift")).head(5).to_dicts()

    now = datetime.now(UTC)
    replace_where(
        settings,
        drift.with_columns(
            pl.lit(day).alias("tx_date"),
            pl.lit(now).cast(pl.Datetime("us", "UTC")).alias("computed_at"),
        ),
        "gold",
        FEATURE_DRIFT,
        f"tx_date = '{day.isoformat()}'",
    )
    summary = pl.DataFrame(
        [
            {
                "tx_date": day,
                "status": status,
                "transactions": cur.height,
                "alerts": alerts.height,
                "score_psi": score_psi,
                "tail_rate": tail_rate,
                "drifted_features": significant.height,
                "top_drifted": json.dumps(top),
                "alert_precision": precision,
                "recall": recall,
                "computed_at": now,
            }
        ]
    ).with_columns(pl.col("computed_at").cast(pl.Datetime("us", "UTC")))
    replace_where(settings, summary, "gold", MONITORING, f"tx_date = '{day.isoformat()}'")

    return DayMonitoring(
        day=day,
        status=status,
        score_psi=score_psi,
        tail_rate=tail_rate,
        drifted_features=significant.height,
        top_features=top,
        alerts=alerts.height,
        alert_precision=precision,
        recall=recall,
    )


def read_monitoring(settings: Settings) -> pl.DataFrame:
    if not table_exists(settings, "gold", MONITORING):
        return pl.DataFrame()
    return scan_table(settings, "gold", MONITORING).sort("tx_date").collect()
