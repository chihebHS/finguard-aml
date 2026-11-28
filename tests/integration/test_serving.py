"""Scoring, monitoring and the alert API end to end on the emulator stack."""

import json
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from confluent_kafka import Consumer
from fastapi.testclient import TestClient
from pydantic import SecretStr

from finguard.common.config import CopilotSettings, MlSettings, ServingSettings, Settings
from finguard.common.lake import read_table
from finguard.common.streaming import kafka_config
from finguard.ingestion.batch import ingest_file
from finguard.ingestion.patterns import ingest_patterns
from finguard.ingestion.sample import patterns_path, write_sample
from finguard.models.train import train
from finguard.monitoring.drift import monitor_day
from finguard.processing.pipeline import run_all
from finguard.serving.api import app
from finguard.serving.model import ScoringModel
from finguard.serving.scoring import score_day

pytestmark = pytest.mark.integration
DAY = date(2022, 9, 9)


def test_score_monitor_and_api(settings: Settings, tmp_path: Path) -> None:
    path = write_sample(tmp_path / "srv_Trans.csv", rows=30_000, seed=31)
    ingest_file(settings, path)
    ingest_patterns(settings, patterns_path(path))
    run_all(settings)
    s = settings.model_copy(
        update={
            "ml": MlSettings(tracking_uri=f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"),
            "serving": ServingSettings(api_key=SecretStr("test-key")),
            "copilot": CopilotSettings(),  # no API key: deterministic template drafter
        }
    )
    train(s)
    model = ScoringModel.load(s)

    for d in (date(2022, 9, 7), date(2022, 9, 8), DAY):
        result = score_day(s, d, model)
    assert result.alerts >= 1
    alerts = read_table(s, "gold", "alerts").filter(pl.col("tx_date") == DAY)
    assert alerts.height == result.alerts
    for reasons in alerts["reasons"]:
        json.loads(reasons)  # strict JSON (no NaN)

    # alerts were published on the queue
    consumer = Consumer(
        {**kafka_config(s), "group.id": "it-alerts", "auto.offset.reset": "earliest"}
    )
    consumer.subscribe([s.streaming.alerts_topic])
    received = 0
    try:
        for _ in range(20):
            msg = consumer.poll(1.0)
            if msg is not None and not msg.error():
                received += 1
                assert json.loads(msg.value())["alert_id"].startswith("ALT-")
                break
    finally:
        consumer.close()
    assert received == 1

    report = monitor_day(s, DAY, model.features, reference=(date(2022, 9, 7), date(2022, 9, 8)))
    assert report.status in {"ok", "watch", "alert"}
    assert report.alerts == result.alerts

    with TestClient(app) as client:
        app.state.settings, app.state.model = s, model
        assert client.get("/health").json()["model_version"] == model.version
        assert client.get("/alerts", params={"date": str(DAY)}).status_code == 401

        headers = {"X-API-Key": "test-key"}
        listed = client.get("/alerts", params={"date": str(DAY), "limit": 5}, headers=headers)
        assert listed.status_code == 200
        first = listed.json()[0]
        assert first["rank"] == 1

        detail = client.get(f"/alerts/{first['alert_id']}", headers=headers).json()
        assert detail["tx_id"] == first["tx_id"]
        assert isinstance(detail["sender_history"], list)

        decided = client.post(
            f"/alerts/{first['alert_id']}/decision",
            json={"decision": "escalate", "analyst": "analyst-1", "comment": "fan-out"},
            headers=headers,
        )
        assert decided.status_code == 201
        open_alerts = client.get(
            "/alerts", params={"date": str(DAY), "open_only": True}, headers=headers
        ).json()
        assert first["alert_id"] not in {a["alert_id"] for a in open_alerts}
        assert client.get("/alerts/ALT-unknown", headers=headers).status_code == 404

        rows = read_table(s, "gold", "tx_features").head(2).select(model.features)
        floats = [c for c, t in rows.schema.items() if t.is_float()]
        # JSON has no NaN / infinity: clients send missing values as null
        features = rows.with_columns(
            pl.when(pl.col(c).is_finite()).then(pl.col(c)).otherwise(None).alias(c) for c in floats
        ).to_dicts()
        scored = client.post(
            "/score",
            json={"transactions": features},
            headers=headers,
        ).json()
        assert len(scored["scores"]) == 2
        bad = client.post(
            "/score", json={"transactions": [{"log_amount_usd": 1.0}]}, headers=headers
        )
        assert bad.status_code == 422

        sar = client.post(f"/alerts/{first['alert_id']}/sar-draft", headers=headers)
        assert sar.status_code == 201
        body = sar.json()
        assert body["valid"] and body["status"] == "pending_review"
        assert "ACCOUNT_" not in body["draft"]["narrative"]  # re-identified for the analyst
        stored = client.get(f"/alerts/{first['alert_id']}/sar-drafts", headers=headers).json()
        assert stored[0]["drafter"] == "template-v1"

        explored = client.get(
            "/explore",
            params={"metric": "laundering_rate", "by": "payment_format"},
            headers=headers,
        ).json()
        assert explored["rows"] and explored["metric_label"] == "Laundering rate"
        assert client.get("/explore", params={"metric": "nope"}, headers=headers).status_code == 422

        account_id = first["from_account_id"]
        found = client.get("/accounts", params={"q": account_id.split(":")[1][:6]}, headers=headers)
        assert any(a["account_id"] == account_id for a in found.json())
        profile = client.get(f"/accounts/{account_id}", headers=headers).json()
        assert profile["out_payments"] >= 1 and profile["counterparties"]
        assert client.get("/accounts/0:NOPE", headers=headers).status_code == 404

        sim = client.post(
            "/simulate",
            json={
                "amount_usd": 9500,
                "payment_format": "ACH",
                "first_payment_to_receiver": True,
                "sender_new_receivers_24h": 5,
                "hour": 3,
            },
            headers=headers,
        ).json()
        assert 0 <= sim["score"] <= 1 and sim["reasons"] and "alerted" in sim
        assert client.post("/simulate", json={"amount_usd": -1}, headers=headers).status_code == 422

        upload = write_sample(tmp_path / "upload_Trans.csv", rows=500, seed=33)
        with upload.open("rb") as fh:
            checked = client.post(
                "/ingest", files={"file": ("upload_Trans.csv", fh, "text/csv")}, headers=headers
            ).json()
        assert checked["rows"] == 500 and checked["accepted"] and "ingestion" not in checked
        with upload.open("rb") as fh:
            committed = client.post(
                "/ingest",
                params={"commit": True},
                files={"file": ("upload_Trans.csv", fh, "text/csv")},
                headers=headers,
            ).json()
        assert committed["ingestion"]["status"] == "succeeded"

        monitoring = client.get("/monitoring", params={"date": str(DAY)}, headers=headers)
        assert monitoring.json()[0]["features"]
