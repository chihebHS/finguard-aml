"""Business-oriented evaluation of transaction scoring.

An AML team cannot review every payment: it works an *alert budget* (e.g. 0.5 % of
transactions). The useful questions are therefore "how much laundering do we catch
within that budget, and how many alerts are true?", plus ranking quality (PR-AUC,
robust to 1:1000 imbalance) and recall per laundering typology.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score, roc_auc_score

BUDGETS = (0.001, 0.005, 0.01)


def budget_metrics(
    y: np.ndarray, scores: np.ndarray, budgets: Sequence[float] = BUDGETS
) -> dict[str, float]:
    """Precision / recall when the top ``budget`` fraction of transactions is alerted."""
    order = np.argsort(-scores, kind="stable")
    positives = max(int(y.sum()), 1)
    out: dict[str, float] = {}
    for b in budgets:
        k = max(round(b * len(y)), 1)
        caught = int(y[order[:k]].sum())
        tag = f"{b * 100:g}pct"
        out[f"recall_at_{tag}"] = caught / positives
        out[f"precision_at_{tag}"] = caught / k
        out[f"alerts_at_{tag}"] = float(k)
    return out


def ranking_metrics(y: np.ndarray, scores: np.ndarray) -> dict[str, float]:
    return {
        "pr_auc": float(average_precision_score(y, scores)),
        "roc_auc": float(roc_auc_score(y, scores)),
        "base_rate": float(y.mean()),
    }


def evaluate(y: np.ndarray, scores: np.ndarray, prefix: str) -> dict[str, float]:
    metrics = {**ranking_metrics(y, scores), **budget_metrics(y, scores)}
    return {f"{prefix}_{k}": v for k, v in metrics.items()}


def daily_budget_metrics(
    dates: pl.Series, y: np.ndarray, scores: np.ndarray, budget: float = 0.005
) -> dict[str, float]:
    """Alert the top ``budget`` of *each day* (how an alert queue is actually staffed)."""
    df = pl.DataFrame({"d": dates, "y": y, "s": scores}).with_columns(
        (
            pl.col("s").rank("ordinal", descending=True).over("d") <= (pl.len().over("d") * budget)
        ).alias("alerted")
    )
    caught = int(df.filter(pl.col("alerted"))["y"].sum())
    alerts = int(df["alerted"].sum())
    tag = f"{budget * 100:g}pct"
    return {
        f"daily_recall_at_{tag}": caught / max(int(y.sum()), 1),
        f"daily_precision_at_{tag}": caught / max(alerts, 1),
    }


def typology_recall(
    typology: pl.Series, y: np.ndarray, scores: np.ndarray, budget: float = 0.005
) -> pl.DataFrame:
    """Share of each typology's laundering rows caught within the alert budget."""
    k = max(round(budget * len(y)), 1)
    threshold = np.sort(scores)[-k]
    df = pl.DataFrame(
        {"typology": typology.fill_null("UNLABELLED"), "y": y, "alerted": scores >= threshold}
    ).filter(pl.col("y") == 1)
    return (
        df.group_by("typology")
        .agg(pl.len().alias("laundering_rows"), pl.col("alerted").mean().alias("recall"))
        .sort("laundering_rows", descending=True)
    )
