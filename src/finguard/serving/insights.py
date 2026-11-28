"""Interactive analytics behind the console: explorer, account profiles, what-if scoring
and file validation. Pure functions over the lakehouse, called by the API."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from finguard.common.config import Settings
from finguard.common.lake import scan_table
from finguard.features.transactions import CATEGORICAL
from finguard.ingestion.batch import scan_transactions
from finguard.quality.contract import DataContract, validate
from finguard.serving.model import ScoringModel
from finguard.serving.scoring import ALERTS, SCORES

# --- explorer ---------------------------------------------------------------------------

METRICS: dict[str, tuple[str, pl.Expr]] = {
    "transactions": ("Transactions", pl.len().cast(pl.Float64)),
    "total_usd": ("Total amount (USD)", pl.col("amount_paid_usd").sum()),
    "avg_usd": ("Average amount (USD)", pl.col("amount_paid_usd").mean()),
    "laundering_count": ("Laundering transactions", pl.col("is_laundering").sum().cast(pl.Float64)),
    "laundering_rate": ("Laundering rate", pl.col("is_laundering").mean()),
    "cross_currency_share": ("Cross-currency share", pl.col("is_cross_currency").mean()),
}
DIMENSIONS: dict[str, tuple[str, pl.Expr]] = {
    "day": ("Day", pl.col("tx_date").cast(pl.String)),
    "payment_format": ("Payment method", pl.col("payment_format")),
    "payment_currency": ("Currency", pl.col("payment_currency")),
    "typology": ("Laundering typology", pl.col("typology").fill_null("none")),
    "hour": ("Hour of day", pl.col("timestamp").dt.hour().cast(pl.String).str.zfill(2)),
    "cross_currency": ("Cross-currency", pl.col("is_cross_currency").cast(pl.String)),
}
ORDERED = {"day", "hour"}


def explore(
    settings: Settings,
    metric: str,
    by: str,
    date_from: date | None = None,
    date_to: date | None = None,
    payment_format: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    if metric not in METRICS or by not in DIMENSIONS:
        raise ValueError(f"metric must be one of {list(METRICS)}, by one of {list(DIMENSIONS)}")
    tx = scan_table(settings, "silver", "transactions")
    if date_from:
        tx = tx.filter(pl.col("tx_date") >= date_from)
    if date_to:
        tx = tx.filter(pl.col("tx_date") <= date_to)
    if payment_format:
        tx = tx.filter(pl.col("payment_format") == payment_format)
    df = (
        tx.group_by(DIMENSIONS[by][1].alias("key"))
        .agg(METRICS[metric][1].alias("value"), pl.len().alias("n"))
        .collect()
    )
    df = df.sort("key") if by in ORDERED else df.sort("value", descending=True)
    rows = df.head(limit).to_dicts()
    return {
        "metric": metric,
        "metric_label": METRICS[metric][0],
        "by": by,
        "by_label": DIMENSIONS[by][0],
        "rows": [
            {"key": str(r["key"]), "value": float(r["value"] or 0), "n": int(r["n"])} for r in rows
        ],
    }


def explore_options() -> dict[str, Any]:
    return {
        "metrics": [{"id": k, "label": v[0]} for k, v in METRICS.items()],
        "dimensions": [{"id": k, "label": v[0]} for k, v in DIMENSIONS.items()],
    }


# --- accounts ---------------------------------------------------------------------------


def search_accounts(settings: Settings, query: str, limit: int = 10) -> list[dict[str, Any]]:
    q = query.strip().upper()
    if len(q) < 3:
        return []
    return (
        scan_table(settings, "silver", "accounts")
        .filter(pl.col("account_id").str.contains(q, literal=True))
        .head(limit)
        .collect()
        .to_dicts()
    )


def account_profile(settings: Settings, account_id: str) -> dict[str, Any] | None:
    tx = (
        scan_table(settings, "silver", "transactions")
        .filter((pl.col("from_account_id") == account_id) | (pl.col("to_account_id") == account_id))
        .select(
            "tx_id",
            "timestamp",
            "from_account_id",
            "to_account_id",
            "amount_paid_usd",
            "payment_format",
            "payment_currency",
            "is_laundering",
            "typology",
        )
        .collect()
    )
    if tx.is_empty():
        return None
    out = tx.filter(pl.col("from_account_id") == account_id)
    inc = tx.filter(pl.col("to_account_id") == account_id)
    edges = pl.concat(
        [
            out.select(
                pl.col("to_account_id").alias("counterparty"),
                pl.lit("out").alias("direction"),
                "amount_paid_usd",
                "is_laundering",
            ),
            inc.select(
                pl.col("from_account_id").alias("counterparty"),
                pl.lit("in").alias("direction"),
                "amount_paid_usd",
                "is_laundering",
            ),
        ]
    ).filter(pl.col("counterparty") != account_id)
    counterparties = (
        edges.group_by("counterparty", "direction")
        .agg(
            pl.len().alias("payments"),
            pl.col("amount_paid_usd").sum().alias("usd"),
            pl.col("is_laundering").any().alias("laundering"),
        )
        .sort("usd", descending=True)
        .head(24)
    )
    alerts = (
        scan_table(settings, "gold", ALERTS)
        .filter((pl.col("from_account_id") == account_id) | (pl.col("to_account_id") == account_id))
        .select("alert_id", "tx_date", "timestamp", "amount_paid_usd", "score", "rank")
        .sort("timestamp", descending=True)
        .head(50)
        .collect()
    )
    return {
        "account_id": account_id,
        "first_seen": tx["timestamp"].min(),
        "last_seen": tx["timestamp"].max(),
        "out_payments": out.height,
        "out_usd": float(out["amount_paid_usd"].sum()),
        "in_payments": inc.height,
        "in_usd": float(inc["amount_paid_usd"].sum()),
        "counterparty_count": edges["counterparty"].n_unique(),
        "laundering_payments": int(tx["is_laundering"].sum()),
        "typologies": sorted(set(tx["typology"].drop_nulls())),
        "counterparties": counterparties.to_dicts(),
        "transactions": tx.sort("timestamp", descending=True).head(50).to_dicts(),
        "alerts": alerts.to_dicts(),
    }


# --- what-if scoring ----------------------------------------------------------------------

REFERENCE_DAY = date(2022, 9, 8)  # last validation day: typical, drift-free behaviour


@dataclass
class Reference:
    features: dict[str, Any]
    alert_threshold: float
    scores: list[float]


_REF: dict[str, Reference] = {}
_REF_LOCK = threading.Lock()


def reference(settings: Settings, model: ScoringModel) -> Reference:
    """Typical feature values (median / mode) and the day's alerting threshold, cached."""
    with _REF_LOCK:
        if model.version not in _REF:
            feats = (
                scan_table(settings, "gold", "tx_features")
                .filter(pl.col("tx_date") == REFERENCE_DAY)
                .select(model.features)
                .collect()
            )
            typical: dict[str, Any] = {}
            for col in model.features:
                s = feats[col]
                if col in CATEGORICAL:
                    typical[col] = s.mode().sort()[0]
                elif s.dtype == pl.Boolean:
                    share = s.cast(pl.Float64).mean()
                    typical[col] = isinstance(share, float) and share >= 0.5
                else:
                    median = s.cast(pl.Float64).fill_nan(None).median()
                    typical[col] = float(median) if isinstance(median, int | float) else 0.0
            scores = (
                scan_table(settings, "gold", SCORES)
                .filter(pl.col("tx_date") == REFERENCE_DAY)
                .select("score")
                .collect()["score"]
                .sort()
            )
            alerts = scan_table(settings, "gold", ALERTS).filter(pl.col("tx_date") == REFERENCE_DAY)
            threshold = alerts.select(pl.col("score").min()).collect().item()
            _REF[model.version] = Reference(
                typical,
                float(threshold or 1.0),
                scores.sample(min(20_000, len(scores)), seed=1).to_list(),
            )
        return _REF[model.version]


def simulate(settings: Settings, model: ScoringModel, inp: dict[str, Any]) -> dict[str, Any]:
    ref = reference(settings, model)
    f = dict(ref.features)
    amount = float(inp["amount_usd"])
    mean = inp.get("sender_avg_payment_usd")
    gap = inp.get("minutes_since_last_payment")
    received = float(inp.get("sender_received_usd_24h", 0))
    f.update(
        {
            "log_amount_usd": math.log1p(amount),
            "payment_format": inp["payment_format"],
            "payment_currency": inp["payment_currency"],
            "receiving_currency": inp["receiving_currency"],
            "is_cross_currency": inp["payment_currency"] != inp["receiving_currency"],
            "is_self_transfer": False,
            "is_same_bank": bool(inp.get("same_bank", False)),
            "is_round_amount": amount % 100 == 0,
            "is_new_edge": bool(inp["first_payment_to_receiver"]),
            "edge_prior_count": 0
            if inp["first_payment_to_receiver"]
            else int(inp.get("prior_payments", 1)),
            "is_reciprocal_edge": bool(inp.get("receiver_paid_sender_before", False)),
            "hour": int(inp["hour"]),
            "snd_min_since_prev_same_dir": None if gap is None else float(gap),
            "snd_out_count_24h": int(inp.get("sender_payments_24h", 0)),
            "snd_new_out_edges_24h": int(inp.get("sender_new_receivers_24h", 0)),
            "snd_in_usd_24h": received,
            "snd_passthrough_24h": received / (amount + 1),
            "snd_mean_usd_same_dir": None if mean is None else float(mean),
            "snd_amount_vs_mean": None if not mean else amount / float(mean),
            "rcv_new_in_edges_24h": int(inp.get("receiver_new_senders_24h", 0)),
        }
    )
    frame = model.frame(pl.DataFrame([f], infer_schema_length=None))
    score = float(model.predict(frame)[0])
    below = sum(1 for s in ref.scores if s < score) / max(len(ref.scores), 1)
    return {
        "score": score,
        "alerted": score >= ref.alert_threshold,
        "alert_threshold": ref.alert_threshold,
        "percentile": below,
        "reference_day": REFERENCE_DAY.isoformat(),
        "reasons": model.reasons(frame, top=6)[0],
        "model_version": model.version,
    }


# --- file validation ------------------------------------------------------------------------


def validate_file(path: Path, contract: DataContract | None = None) -> dict[str, Any]:
    """Check an uploaded *_Trans.csv against the data contract without writing anything."""
    contract = contract or DataContract.named("transactions_raw")
    df = scan_transactions(path, contract).collect()
    result = validate(df, contract)
    q = result.quarantine
    errors = (
        q.select(pl.col("_errors").str.split("; "))
        .explode("_errors")
        .group_by("_errors")
        .len()
        .sort("len", descending=True)
        .rename({"_errors": "rule", "len": "rows"})
        .to_dicts()
        if q.height
        else []
    )
    valid = result.valid
    return {
        "rows": result.total,
        "valid": valid.height,
        "quarantined": q.height,
        "quarantine_ratio": result.quarantine_ratio,
        "max_quarantine_ratio": contract.max_quarantine_ratio,
        "accepted": result.quarantine_ratio <= contract.max_quarantine_ratio,
        "contract": f"{contract.name} v{contract.version}",
        "errors": errors,
        "sample_quarantine": q.select("_source_seq", *contract.columns[:6], "_errors")
        .head(8)
        .to_dicts(),
        "period": [str(valid["timestamp"].min()), str(valid["timestamp"].max())]
        if valid.height
        else None,
        "laundering_rows": int(valid["is_laundering"].sum()) if valid.height else 0,
    }
