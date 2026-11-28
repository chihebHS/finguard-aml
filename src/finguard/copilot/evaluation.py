"""Evaluation of the SAR copilot on a golden set of alerts with known outcomes.

Golden set: alerts from the test days whose ground truth is known. Laundering alerts are
sampled per typology; benign alerts are false positives of the scoring model.

Metrics
- Guardrails (deterministic): schema validity, validator pass rate (first pass and after
  revision), citation errors, invented amounts, raw-identifier leaks.
- Task quality: typology accuracy on laundering cases; decision accuracy (laundering ->
  escalate / file_sar, benign -> close / request_information).
- Groundedness (LLM-as-judge, optional): faithfulness and completeness scored 1-5 by a
  second model against the facts. This is a proxy and must be calibrated against human
  review before anyone relies on it.
- Operations: latency, tokens, cost per draft.
Results are logged to MLflow (experiment ``finguard-copilot``) with the prompt version.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import mlflow
import numpy as np
import polars as pl

from finguard.common.config import Settings
from finguard.common.lake import scan_table
from finguard.copilot.case import Case
from finguard.copilot.draft import PROMPT_VERSION, Drafter, SarDraft
from finguard.copilot.graph import CopilotResult, run_copilot
from finguard.copilot.llm import ChatClient
from finguard.serving.scoring import ALERTS

TEST_DAYS = (date(2022, 9, 9), date(2022, 9, 10))
ESCALATE = {"escalate", "file_sar"}

JUDGE_SYSTEM = """You review a draft suspicious activity report against the case facts.
Score two criteria from 1 (poor) to 5 (excellent):
- faithfulness: every statement in the draft is supported by the facts; 5 means no
  unsupported or contradicted claim.
- completeness: the narrative covers who, what, when, where, why it is suspicious, and a
  recommended action.
Return JSON: {"faithfulness": int, "completeness": int, "unsupported_claims": [str]}."""


@dataclass(frozen=True)
class GoldenCase:
    alert_id: str
    is_laundering: bool
    typology: str  # ground truth, "BENIGN" for false positives


def golden_set(
    settings: Settings, per_typology: int = 2, benign: int = 8, seed: int = 42
) -> list[GoldenCase]:
    alerts = scan_table(settings, "gold", ALERTS).filter(pl.col("tx_date").is_in(TEST_DAYS))
    truth = (
        scan_table(settings, "silver", "transactions")
        .filter(pl.col("tx_date").is_in(TEST_DAYS))
        .select("tx_id", "is_laundering", "typology")
    )
    df = alerts.select("alert_id", "tx_id").join(truth, on="tx_id").collect()
    positives = (
        df.filter(pl.col("is_laundering") & pl.col("typology").is_not_null())
        .sort("alert_id")
        .group_by("typology", maintain_order=True)
        .map_groups(lambda g: g.sample(min(per_typology, g.height), seed=seed))
    )
    negatives = df.filter(~pl.col("is_laundering")).sort("alert_id")
    negatives = negatives.sample(min(benign, negatives.height), seed=seed)
    cases = [
        GoldenCase(r["alert_id"], True, r["typology"]) for r in positives.iter_rows(named=True)
    ]
    cases += [GoldenCase(r["alert_id"], False, "BENIGN") for r in negatives.iter_rows(named=True)]
    return sorted(cases, key=lambda c: c.alert_id)


def judge(client: ChatClient, case: Case, draft: SarDraft) -> dict[str, Any]:
    user = f"FACTS:\n{case.facts_block()}\n\nDRAFT:\n{draft.model_dump_json(indent=1)}"
    r = client.json(JUDGE_SYSTEM, user)
    return {
        "faithfulness": int(r.content.get("faithfulness", 0)),
        "completeness": int(r.content.get("completeness", 0)),
        "unsupported_claims": r.content.get("unsupported_claims", []),
        "judge_tokens": r.usage.prompt_tokens + r.usage.completion_tokens,
    }


def _row(golden: GoldenCase, result: CopilotResult) -> dict[str, Any]:
    d = result.draft
    issues = " | ".join(result.issues)
    return {
        "alert_id": golden.alert_id,
        "truth_typology": golden.typology,
        "is_laundering": golden.is_laundering,
        "schema_valid": d is not None,
        "valid": result.valid,
        "first_pass": result.valid and result.attempts == 1,
        "attempts": result.attempts,
        "citation_error": "unknown" in issues or "at least two facts" in issues,
        "invented_amount": "amounts not found" in issues,
        "pii_leak": "raw account" in issues,
        "drafter_error": "drafter error" in issues,
        "pred_typology": d.typology if d else None,
        "recommendation": d.recommendation if d else None,
        "typology_correct": bool(d and d.typology == golden.typology),
        "decision_correct": bool(d and ((d.recommendation in ESCALATE) == golden.is_laundering)),
        "seconds": result.seconds,
        "tokens": result.usage.prompt_tokens + result.usage.completion_tokens,
        "issues": issues,
    }


def evaluate_copilot(
    settings: Settings,
    drafter: Drafter,
    cases: list[GoldenCase],
    use_judge: bool = True,
    log: bool = True,
    case_cache: dict[str, Case] | None = None,
) -> tuple[pl.DataFrame, dict[str, float]]:
    judge_client = (
        ChatClient(settings.copilot, model=settings.copilot.judge_model)
        if use_judge and settings.copilot.enabled
        else None
    )
    rows, total_cost = [], 0.0
    for golden in cases:
        cached = case_cache.get(golden.alert_id) if case_cache is not None else None
        result = run_copilot(settings, golden.alert_id, drafter, store=False, case=cached)
        if case_cache is not None:
            case_cache[golden.alert_id] = result.case
        row = _row(golden, result)
        total_cost += result.usage.cost(settings.copilot)
        if judge_client and result.draft is not None:
            try:
                row.update(judge(judge_client, result.case, result.draft))
            except Exception as exc:  # a judge failure must not sink the whole run
                row["judge_error"] = str(exc)[:200]
        rows.append(row)
    df = pl.DataFrame(rows, infer_schema_length=None)
    metrics = summarize(df)
    metrics["cost_usd_per_draft"] = total_cost / max(len(cases), 1)
    if log:
        _log(settings, drafter, df, metrics)
    return df, metrics


def summarize(df: pl.DataFrame) -> dict[str, float]:
    pos, neg = df.filter(pl.col("is_laundering")), df.filter(~pl.col("is_laundering"))
    m = {
        "n_cases": float(df.height),
        "schema_valid_rate": df["schema_valid"].mean(),
        "validation_pass_rate": df["valid"].mean(),
        "first_pass_rate": df["first_pass"].mean(),
        "citation_error_rate": df["citation_error"].mean(),
        "invented_amount_rate": df["invented_amount"].mean(),
        "pii_leak_rate": df["pii_leak"].mean(),
        "drafter_error_rate": df["drafter_error"].mean(),
        "typology_accuracy": pos["typology_correct"].mean() if pos.height else None,
        "decision_accuracy": df["decision_correct"].mean(),
        "laundering_escalation_rate": pos["decision_correct"].mean() if pos.height else None,
        "benign_close_rate": neg["decision_correct"].mean() if neg.height else None,
        "latency_p50_s": float(np.median(df["seconds"].to_numpy())),
        "latency_p95_s": float(np.quantile(df["seconds"].to_numpy(), 0.95)),
        "tokens_per_draft": df["tokens"].mean(),
    }
    if "faithfulness" in df.columns:
        m["judge_faithfulness"] = df["faithfulness"].drop_nulls().mean()
        m["judge_completeness"] = df["completeness"].drop_nulls().mean()
    return {k: float(v) for k, v in m.items() if isinstance(v, int | float)}


def _log(settings: Settings, drafter: Drafter, df: pl.DataFrame, metrics: dict[str, float]) -> None:
    mlflow.set_tracking_uri(settings.ml.tracking_uri)
    mlflow.set_experiment("finguard-copilot")
    with mlflow.start_run(run_name=f"eval-{drafter.name}"):
        mlflow.log_params(
            {
                "drafter": drafter.name,
                "prompt_version": PROMPT_VERSION,
                "judge_model": settings.copilot.judge_model if settings.copilot.enabled else "none",
                "max_revisions": settings.copilot.max_revisions,
            }
        )
        mlflow.log_metrics(metrics)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            path.write_text(json.dumps(df.to_dicts(), indent=1, default=str), encoding="utf-8")
            mlflow.log_artifact(str(path))
