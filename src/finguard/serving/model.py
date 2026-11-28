"""The registered model as used in production: load by alias, score, explain."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import lightgbm as lgb
import mlflow
import numpy as np
import pandas as pd
import polars as pl
from mlflow import MlflowClient

from finguard.common.config import Settings
from finguard.common.storage import get_blob_service_client
from finguard.models.frames import apply_categories, to_pandas

MODEL_FILE = "model.txt"
META_FILE = "metadata.json"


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
        if settings.ml.model_dir:  # deployed: exported model, no tracking server
            return cls.from_location(settings, settings.ml.model_dir)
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

    def export(self, directory: Path) -> Path:
        """Write the booster (native LightGBM text, categories included) and its metadata."""
        directory.mkdir(parents=True, exist_ok=True)
        self.booster.save_model(str(directory / MODEL_FILE))
        meta = {
            "name": self.name,
            "version": self.version,
            "run_id": self.run_id,
            "threshold": self.threshold,
            "metrics": self.metrics,
        }
        (directory / META_FILE).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return directory

    @classmethod
    def from_dir(cls, directory: Path) -> ScoringModel:
        meta = json.loads((directory / META_FILE).read_text(encoding="utf-8"))
        return cls(
            booster=lgb.Booster(model_file=str(directory / MODEL_FILE)),
            name=meta["name"],
            version=str(meta["version"]),
            run_id=meta["run_id"],
            threshold=meta["threshold"],
            metrics=meta["metrics"],
        )

    @classmethod
    def from_location(cls, settings: Settings, location: str) -> ScoringModel:
        """A local directory, or ``az://<container>/<prefix>`` in the data lake."""
        if not location.startswith("az://"):
            return cls.from_dir(Path(location))
        container, _, prefix = location.removeprefix("az://").partition("/")
        client = get_blob_service_client(settings).get_container_client(container)
        with tempfile.TemporaryDirectory() as tmp:
            for name in (MODEL_FILE, META_FILE):
                data = client.download_blob(f"{prefix}/{name}").readall()
                (Path(tmp) / name).write_bytes(data)
            return cls.from_dir(Path(tmp))

    def publish(self, settings: Settings, location: str) -> str:
        """Export locally, or upload to ``az://<container>/<prefix>``."""
        if not location.startswith("az://"):
            return str(self.export(Path(location)))
        container, _, prefix = location.removeprefix("az://").partition("/")
        client = get_blob_service_client(settings).get_container_client(container)
        with tempfile.TemporaryDirectory() as tmp:
            self.export(Path(tmp))
            for name in (MODEL_FILE, META_FILE):
                data = (Path(tmp) / name).read_bytes()
                client.upload_blob(f"{prefix}/{name}", data, overwrite=True)
        return location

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
