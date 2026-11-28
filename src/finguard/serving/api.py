"""FinGuard alert API (FastAPI).

    uv run finguard serve            # http://127.0.0.1:8000/docs

Endpoints serve the analyst workflow: list the day's alert queue, open an alert with
its SHAP reasons and the sender's recent history, record a decision (the feedback
that becomes tomorrow's labels), score feature vectors on demand, and read the
monitoring report. Protected by an ``X-API-Key`` header when ``FINGUARD_SERVING__API_KEY``
is set (on Azure: Entra ID tokens validated by API Management).
"""

from __future__ import annotations

import hmac
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

import polars as pl
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from finguard import __version__
from finguard.common.config import Settings, get_settings
from finguard.common.lake import scan_table, table_exists, write_table
from finguard.monitoring.drift import FEATURE_DRIFT, MONITORING
from finguard.serving.model import ScoringModel
from finguard.serving.scoring import ALERTS

DECISIONS = "alert_decisions"
Decision = Literal["escalate", "dismiss", "sar_filed"]


class Reason(BaseModel):
    feature: str
    value: Any
    contribution: float


class Alert(BaseModel):
    alert_id: str
    tx_id: str
    tx_date: date
    timestamp: datetime
    from_account_id: str
    to_account_id: str
    amount_paid_usd: float
    payment_format: str
    payment_currency: str
    receiving_currency: str
    score: float
    rank: int
    model_version: str
    reasons: list[Reason]
    decision: Decision | None = None


class AlertDetail(Alert):
    sender_history: list[dict[str, Any]]


class DecisionIn(BaseModel):
    decision: Decision
    analyst: str = Field(min_length=2, max_length=64)
    comment: str | None = Field(default=None, max_length=2000)


class ScoreIn(BaseModel):
    transactions: list[dict[str, Any]] = Field(min_length=1, max_length=1000)


class ScoreOut(BaseModel):
    model_version: str
    scores: list[float]
    reasons: list[list[Reason]]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.settings = get_settings()
    try:
        app.state.model = ScoringModel.load(app.state.settings)
    except Exception as exc:  # the API still serves alerts without a model
        app.state.model = None
        app.state.model_error = str(exc)
    yield


app = FastAPI(
    title="FinGuard AML alert API",
    version=__version__,
    description="Alert queue, explanations, analyst decisions and monitoring.",
    lifespan=lifespan,
)


def settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def require_api_key(
    settings: Annotated[Settings, Depends(settings_dep)],
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    expected = settings.serving.api_key
    if expected is None:
        return
    if x_api_key is None or not hmac.compare_digest(x_api_key, expected.get_secret_value()):
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


def model_dep(request: Request) -> ScoringModel:
    model: ScoringModel | None = request.app.state.model
    if model is None:
        raise HTTPException(status_code=503, detail="no champion model available")
    return model


SettingsDep = Annotated[Settings, Depends(settings_dep)]
Protected = [Depends(require_api_key)]


def _decisions(settings: Settings) -> pl.DataFrame:
    if not table_exists(settings, "gold", DECISIONS):
        return pl.DataFrame(schema={"alert_id": pl.String, "decision": pl.String})
    return (
        scan_table(settings, "gold", DECISIONS)
        .sort("decided_at")
        .group_by("alert_id")
        .agg(pl.col("decision").last())
        .collect()
    )


def _to_alert(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, "reasons": json.loads(row["reasons"])}


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    model: ScoringModel | None = request.app.state.model
    return {"status": "ok", "model_version": model.version if model else None}


@app.get("/model", dependencies=Protected)
def model_info(model: Annotated[ScoringModel, Depends(model_dep)]) -> dict[str, Any]:
    keys = ("test_pr_auc", "test_daily_recall_at_0.5pct", "baseline_test_pr_auc")
    return {
        "name": model.name,
        "version": model.version,
        "run_id": model.run_id,
        "features": len(model.features),
        "reference_threshold": model.threshold,
        "metrics": {k: model.metrics.get(k) for k in keys},
    }


@app.get("/alerts", dependencies=Protected, response_model=list[Alert])
def list_alerts(
    settings: SettingsDep,
    day: Annotated[date, Query(alias="date")],
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    open_only: bool = False,
) -> list[dict[str, Any]]:
    if not table_exists(settings, "gold", ALERTS):
        return []
    alerts = (
        scan_table(settings, "gold", ALERTS)
        .filter(pl.col("tx_date") == day)
        .sort("rank")
        .collect()
        .join(_decisions(settings), on="alert_id", how="left")
    )
    if open_only:
        alerts = alerts.filter(pl.col("decision").is_null())
    return [_to_alert(r) for r in alerts.slice(offset, limit).iter_rows(named=True)]


@app.get("/alerts/{alert_id}", dependencies=Protected, response_model=AlertDetail)
def get_alert(alert_id: str, settings: SettingsDep) -> dict[str, Any]:
    tx_id = alert_id.removeprefix("ALT-")
    alert = (
        scan_table(settings, "gold", ALERTS)
        .filter(pl.col("alert_id") == alert_id)
        .collect()
        .join(_decisions(settings), on="alert_id", how="left")
    )
    if alert.is_empty():
        raise HTTPException(status_code=404, detail="alert not found")
    row = alert.row(0, named=True)
    history = (
        scan_table(settings, "silver", "transactions")
        .filter(
            (pl.col("from_account_id") == row["from_account_id"])
            & (pl.col("timestamp") <= row["timestamp"])
            & (pl.col("tx_id") != tx_id)
        )
        .sort("timestamp", descending=True)
        .head(10)
        .select(
            "tx_id",
            "timestamp",
            "to_account_id",
            "amount_paid_usd",
            "payment_format",
            "payment_currency",
        )
        .collect()
    )
    return {**_to_alert(row), "sender_history": history.to_dicts()}


@app.post("/alerts/{alert_id}/decision", dependencies=Protected, status_code=201)
def decide(alert_id: str, body: DecisionIn, settings: SettingsDep) -> dict[str, Any]:
    exists = (
        scan_table(settings, "gold", ALERTS)
        .filter(pl.col("alert_id") == alert_id)
        .select(pl.len())
        .collect()
        .item()
    )
    if not exists:
        raise HTTPException(status_code=404, detail="alert not found")
    decided_at = datetime.now(UTC)
    record: dict[str, Any] = {
        "alert_id": alert_id,
        "decision": body.decision,
        "analyst": body.analyst,
        "comment": body.comment,
        "decided_at": decided_at,
    }
    df = pl.DataFrame([record]).with_columns(pl.col("decided_at").cast(pl.Datetime("us", "UTC")))
    write_table(settings, df, "gold", DECISIONS)
    return {**record, "decided_at": decided_at.isoformat()}


@app.post("/alerts/{alert_id}/sar-draft", dependencies=Protected, status_code=201)
def create_sar_draft(alert_id: str, settings: SettingsDep) -> dict[str, Any]:
    """Run the SAR copilot: facts -> retrieval -> draft -> validation (status pending_review)."""
    from finguard.copilot.graph import reidentified, run_copilot

    try:
        result = run_copilot(settings, alert_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="alert not found") from exc
    return {
        "alert_id": alert_id,
        "status": "pending_review",
        "drafter": result.drafter,
        "valid": result.valid,
        "issues": result.issues,
        "attempts": result.attempts,
        "draft": reidentified(result),
        "facts": [f.text for f in result.case.facts],
        "guidance": result.guidance_ids,
    }


@app.get("/alerts/{alert_id}/sar-drafts", dependencies=Protected)
def list_sar_drafts(alert_id: str, settings: SettingsDep) -> list[dict[str, Any]]:
    from finguard.copilot.graph import SAR_DRAFTS

    if not table_exists(settings, "gold", SAR_DRAFTS):
        return []
    rows = (
        scan_table(settings, "gold", SAR_DRAFTS)
        .filter(pl.col("alert_id") == alert_id)
        .sort("created_at", descending=True)
        .collect()
        .to_dicts()
    )
    for r in rows:
        r["indicators"], r["issues"] = json.loads(r["indicators"]), json.loads(r["issues"])
    return rows


@app.post("/score", dependencies=Protected, response_model=ScoreOut)
def score(body: ScoreIn, model: Annotated[ScoringModel, Depends(model_dep)]) -> dict[str, Any]:
    """Score precomputed feature vectors (the 59 ``gold/tx_features`` columns; null = missing)."""
    df = pl.DataFrame(body.transactions, infer_schema_length=None)
    try:
        frame = model.frame(df)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "model_version": model.version,
        "scores": model.predict(frame).tolist(),
        "reasons": model.reasons(frame),
    }


@app.get("/monitoring", dependencies=Protected)
def monitoring(
    settings: SettingsDep, day: Annotated[date | None, Query(alias="date")] = None
) -> list[dict[str, Any]]:
    if not table_exists(settings, "gold", MONITORING):
        return []
    report = scan_table(settings, "gold", MONITORING).sort("tx_date")
    if day:
        report = report.filter(pl.col("tx_date") == day)
    rows = report.collect().to_dicts()
    for r in rows:
        r["top_drifted"] = json.loads(r["top_drifted"])
    if day and rows and table_exists(settings, "gold", FEATURE_DRIFT):
        rows[0]["features"] = (
            scan_table(settings, "gold", FEATURE_DRIFT)
            .filter(pl.col("tx_date") == day)
            # unexpected drift first: that is what needs a human look
            .sort(["expected_drift", "psi"], descending=[False, True])
            .select("feature", "psi", "status", "expected_drift")
            .collect()
            .to_dicts()
        )
    return rows
