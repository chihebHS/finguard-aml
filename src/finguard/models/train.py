"""Train, evaluate, explain and register the transaction scoring model.

- Chronological split inside 2022-09-02 → 09-10 (09-01 only feeds feature history:
  no past for its rows; after 09-10 the dataset is an artefact, see the data profile).
- Baseline: transparent scenario rules, the kind legacy monitoring systems use.
- Model: LightGBM with native categoricals, early stopping on validation PR-AUC.
- Operating point: alert budget of 0.5 % of transactions, threshold set on validation.
- Explanations: exact per-transaction SHAP values from LightGBM (``pred_contrib``).
- MLflow: params, metrics, artefacts, model + signature; registered with the
  ``challenger`` alias, promoted to ``champion`` only if it beats the current one.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import lightgbm as lgb
import matplotlib
import mlflow
import numpy as np
import pandas as pd
import polars as pl
from deltalake import DeltaTable
from mlflow import MlflowClient
from mlflow.models import infer_signature

from finguard.common.config import Settings
from finguard.common.lake import scan_table, storage_options, table_uri
from finguard.features.transactions import CATEGORICAL, feature_columns
from finguard.models.evaluation import daily_budget_metrics, evaluate, typology_recall

matplotlib.use("Agg")
import matplotlib.pyplot as plt

FEATURES_TABLE = "tx_features"
SPLITS = {
    "train": (date(2022, 9, 2), date(2022, 9, 6)),
    "valid": (date(2022, 9, 7), date(2022, 9, 8)),
    "test": (date(2022, 9, 9), date(2022, 9, 10)),
}
ALERT_BUDGET = 0.005
SHAP_SAMPLE = 50_000
PARAMS: dict[str, Any] = {
    "objective": "binary",
    "metric": "average_precision",
    "learning_rate": 0.05,
    "num_leaves": 63,
    "min_child_samples": 200,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "scale_pos_weight": 10.0,
    "seed": 42,
    "verbose": -1,
}


@dataclass
class TrainingResult:
    run_id: str
    model_version: str
    metrics: dict[str, float]
    threshold: float
    promoted: bool
    importance: pl.DataFrame
    typologies: pl.DataFrame
    params: dict[str, Any] = field(default_factory=dict)


def load_split(features: pl.LazyFrame, name: str) -> pl.DataFrame:
    start, end = SPLITS[name]
    return features.filter(pl.col("tx_date").is_between(start, end)).collect()


def to_pandas(df: pl.DataFrame, columns: list[str]) -> pd.DataFrame:
    """LightGBM-ready frame: categoricals kept, booleans as ints, inf as missing."""
    numeric = [c for c in columns if c not in CATEGORICAL]
    out = df.select(
        *[pl.col(c).cast(pl.String) for c in CATEGORICAL],
        *[pl.col(c).cast(pl.Float32) for c in numeric],
    ).with_columns(
        [pl.when(pl.col(c).is_infinite()).then(None).otherwise(pl.col(c)).alias(c) for c in numeric]
    )
    pdf = out.to_pandas()
    for c in CATEGORICAL:
        pdf[c] = pdf[c].astype("category")
    return pdf[columns]


def align_categories(frame: pd.DataFrame, reference: pd.DataFrame) -> pd.DataFrame:
    for c in CATEGORICAL:
        frame[c] = pd.Categorical(frame[c], categories=reference[c].cat.categories)
    return frame


def rules_baseline(df: pl.DataFrame) -> np.ndarray:
    """Scenario-rule score: new counterparty, ACH, large amount, recent fan-out."""
    score = (
        pl.col("is_new_edge").cast(pl.Float64) * 2
        + (pl.col("payment_format") == "ACH").cast(pl.Float64) * 2
        + (pl.col("log_amount_usd") / 10)
        + (pl.col("snd_new_out_edges_24h") >= 3).cast(pl.Float64)
    )
    return df.select(score.fill_null(0)).to_series().to_numpy()


def explain(
    booster: lgb.Booster, frame: pd.DataFrame, columns: list[str]
) -> tuple[np.ndarray, pl.DataFrame]:
    contrib = np.asarray(booster.predict(frame, pred_contrib=True))[:, :-1]  # last col = bias
    importance = pl.DataFrame(
        {"feature": columns, "mean_abs_shap": np.abs(contrib).mean(axis=0)}
    ).sort("mean_abs_shap", descending=True)
    return contrib, importance


def _plot_importance(importance: pl.DataFrame, path: Path) -> None:
    top = importance.head(20).reverse()
    fig, ax = plt.subplots(figsize=(8, 7))
    ax.barh(top["feature"].to_list(), top["mean_abs_shap"].to_list(), color="#2563eb")
    ax.set_xlabel("mean |SHAP value| (log-odds)")
    ax.set_title("Top 20 features, test set")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def _promote_if_better(client: MlflowClient, name: str, version: str, test_pr_auc: float) -> bool:
    client.set_registered_model_alias(name, "challenger", version)
    try:
        champion = client.get_model_version_by_alias(name, "champion")
        best = client.get_run(str(champion.run_id)).data.metrics.get("test_pr_auc", 0.0)
    except Exception:
        best = -1.0
    if test_pr_auc > best:
        client.set_registered_model_alias(name, "champion", version)
        return True
    return False


def train(settings: Settings) -> TrainingResult:
    features = scan_table(settings, "gold", FEATURES_TABLE)
    data_version = DeltaTable(
        table_uri(settings, "gold", FEATURES_TABLE), storage_options=storage_options(settings)
    ).version()
    splits = {name: load_split(features, name) for name in SPLITS}
    columns = feature_columns(splits["train"].schema)

    frames = {name: to_pandas(df, columns) for name, df in splits.items()}
    for name in ("valid", "test"):
        frames[name] = align_categories(frames[name], frames["train"])
    labels = {name: df["is_laundering"].cast(pl.Int8).to_numpy() for name, df in splits.items()}

    train_set = lgb.Dataset(frames["train"], labels["train"], categorical_feature=CATEGORICAL)
    valid_set = lgb.Dataset(frames["valid"], labels["valid"], reference=train_set)
    booster = lgb.train(
        PARAMS,
        train_set,
        num_boost_round=3000,
        valid_sets=[valid_set],
        callbacks=[lgb.early_stopping(100, verbose=False), lgb.log_evaluation(50)],
    )

    scores = {name: np.asarray(booster.predict(frames[name])) for name in ("valid", "test")}
    threshold = float(np.quantile(scores["valid"], 1 - ALERT_BUDGET))
    metrics = {
        **evaluate(labels["valid"], scores["valid"], "valid"),
        **evaluate(labels["test"], scores["test"], "test"),
        **evaluate(labels["test"], rules_baseline(splits["test"]), "baseline_test"),
        **{
            f"{prefix}_{k}": v
            for prefix, (split, s) in {
                "valid": ("valid", scores["valid"]),
                "test": ("test", scores["test"]),
                "baseline_test": ("test", rules_baseline(splits["test"])),
            }.items()
            for k, v in daily_budget_metrics(
                splits[split]["tx_date"], labels[split], s, ALERT_BUDGET
            ).items()
        },
        "best_iteration": float(booster.best_iteration),
        "test_alert_rate_at_threshold": float((scores["test"] >= threshold).mean()),
        "test_recall_at_threshold": float(
            (scores["test"][labels["test"] == 1] >= threshold).mean()
        ),
    }
    # TreeSHAP is costly: explain all positives plus a random sample of negatives.
    rng = np.random.default_rng(42)
    negatives = np.flatnonzero(labels["test"] == 0)
    sample = np.concatenate(
        [
            np.flatnonzero(labels["test"] == 1),
            rng.choice(negatives, size=min(SHAP_SAMPLE, len(negatives)), replace=False),
        ]
    )
    _, importance = explain(booster, frames["test"].iloc[np.sort(sample)], columns)
    typologies = typology_recall(splits["test"]["typology"], labels["test"], scores["test"])

    mlflow.set_tracking_uri(settings.ml.tracking_uri)
    mlflow.set_experiment(settings.ml.experiment)
    with mlflow.start_run(run_name="lgbm-tx-scoring") as run:
        mlflow.log_params(
            {
                **PARAMS,
                **{f"split_{k}": f"{a}..{b}" for k, (a, b) in SPLITS.items()},
                "alert_budget": ALERT_BUDGET,
                "threshold": threshold,
                "n_features": len(columns),
                "features_table_version": data_version,
                **{f"rows_{k}": len(v) for k, v in labels.items()},
            }
        )
        mlflow.log_metrics(metrics)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            importance.write_csv(out / "feature_importance.csv")
            typologies.write_csv(out / "typology_recall.csv")
            _plot_importance(importance, out / "feature_importance.png")
            (out / "features.json").write_text(json.dumps(columns, indent=2))
            mlflow.log_artifacts(tmp)
        info = mlflow.lightgbm.log_model(
            booster,
            name="model",
            signature=infer_signature(frames["test"].head(100), scores["test"][:100]),
            registered_model_name=settings.ml.registered_model,
        )
        version = str(info.registered_model_version)
        client = MlflowClient()
        client.set_model_version_tag(
            settings.ml.registered_model, version, "threshold", f"{threshold:.6f}"
        )
        promoted = _promote_if_better(
            client, settings.ml.registered_model, version, metrics["test_pr_auc"]
        )

    return TrainingResult(
        run_id=run.info.run_id,
        model_version=version,
        metrics=metrics,
        threshold=threshold,
        promoted=promoted,
        importance=importance,
        typologies=typologies,
        params=PARAMS,
    )
