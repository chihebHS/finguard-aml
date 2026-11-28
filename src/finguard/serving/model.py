"""The registered model as used in production: load by alias, score, explain."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import lightgbm as lgb
import mlflow
import numpy as np
import pandas as pd
import polars as pl
from mlflow import MlflowClient

from finguard.common.config import Settings
from finguard.models.frames import apply_categories, to_pandas


@dataclass
class ScoringModel:
    booster: lgb.Booster
    name: str
    version: str
    run_id: str
    threshold: float | None
    metrics: dict[str, float] = field(default_factory=dict)

    @classmethod
    def load(cls, settings: Settings, alias: str = "champion") -> ScoringModel:
        mlflow.set_tracking_uri(settings.ml.tracking_uri)
        client = MlflowClient()
        name = settings.ml.registered_model
        mv = client.get_model_version_by_alias(name, alias)
        booster = mlflow.lightgbm.load_model(f"models:/{name}@{alias}")
        threshold = mv.tags.get("threshold")
        run = client.get_run(str(mv.run_id))
        return cls(
            booster=booster,
            name=name,
            version=str(mv.version),
            run_id=str(mv.run_id),
            threshold=float(threshold) if threshold else None,
            metrics=dict(run.data.metrics),
        )

    @property
    def features(self) -> list[str]:
        return list(self.booster.feature_name())

    def frame(self, df: pl.DataFrame) -> pd.DataFrame:
        missing = [c for c in self.features if c not in df.columns]
        if missing:
            raise ValueError(f"missing features: {missing}")
        frame = to_pandas(df, self.features)
        return apply_categories(frame, self.booster.pandas_categorical or [])

    def predict(self, frame: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.booster.predict(frame))

    def reasons(self, frame: pd.DataFrame, top: int = 3) -> list[list[dict[str, Any]]]:
        """Top features pushing each score up (exact TreeSHAP, log-odds units)."""
        contrib = np.asarray(self.booster.predict(frame, pred_contrib=True))[:, :-1]
        names = self.features
        out = []
        for i, row in enumerate(contrib):
            best = np.argsort(-row)[:top]
            out.append(
                [
                    {
                        "feature": names[j],
                        "value": _jsonable(frame.iat[i, j]),
                        "contribution": round(float(row[j]), 4),
                    }
                    for j in best
                    if row[j] > 0
                ]
            )
        return out


def _jsonable(value: object) -> object:
    """Strict-JSON value: numpy scalars unwrapped, NaN / infinity become null."""
    if isinstance(value, np.generic):
        value = value.item()
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return None
    return value if isinstance(value, int | float | str | bool) else str(value)
