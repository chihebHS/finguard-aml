"""SAR copilot workflow (LangGraph).

    assemble -> retrieve -> draft -> validate --(issues, budget left)--> revise -> validate
                                              \\--(ok or budget spent)--> END

The draft is stored with status ``pending_review``. The copilot never files anything:
an analyst edits and approves it, and the decision goes through the alert API.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypedDict

import polars as pl
from langgraph.graph import END, START, StateGraph

from finguard.common.config import Settings
from finguard.common.lake import write_table
from finguard.copilot.case import Case, build_case
from finguard.copilot.draft import PROMPT_VERSION, Drafter, SarDraft, make_drafter, validate_draft
from finguard.copilot.knowledge import Chunk, KnowledgeBase, default_knowledge_base
from finguard.copilot.llm import Usage

SAR_DRAFTS = "sar_drafts"
ALWAYS = ("sar-narrative", "false-positives")


class State(TypedDict, total=False):
    alert_id: str
    case: Case
    guidance: list[Chunk]
    raw: dict[str, Any]
    draft: SarDraft | None
    issues: list[str]
    attempts: int
    usage: Usage


@dataclass
class CopilotResult:
    alert_id: str
    drafter: str
    draft: SarDraft | None
    issues: list[str]
    attempts: int
    usage: Usage
    seconds: float
    case: Case
    guidance_ids: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.draft is not None and not self.issues


def retrieval_query(case: Case) -> str:
    words = " ".join(h.replace("-", " ") for h in case.typology_hints)
    return f"{words} {case.facts_block()}"


def build_graph(settings: Settings, drafter: Drafter, kb: KnowledgeBase) -> Any:
    def assemble(state: State) -> State:
        case = state.get("case") or build_case(settings, state["alert_id"])
        return {"case": case, "attempts": 0, "usage": Usage()}

    def retrieve(state: State) -> State:
        found = [c for c, _ in kb.search(retrieval_query(state["case"]), k=4)]
        extra = [kb.by_id[i] for i in ALWAYS if i not in {c.id for c in found}]
        return {"guidance": found + extra}

    def draft(state: State) -> State:
        try:
            raw, usage = drafter.draft(state["case"], state["guidance"])
            state["usage"].add(usage)
        except Exception as exc:  # an LLM outage becomes a rejected draft, not a crash
            raw = {"error": f"drafter failed: {exc}"}
        return {"raw": raw, "attempts": state["attempts"] + 1}

    def validate(state: State) -> State:
        ids = {c.id for c in state["guidance"]}
        parsed, issues = validate_draft(state["raw"], state["case"], ids)
        return {"draft": parsed, "issues": issues}

    def revise(state: State) -> State:
        try:
            raw, usage = drafter.revise(
                state["case"], state["guidance"], state["raw"], state["issues"]
            )
            state["usage"].add(usage)
        except Exception as exc:
            raw = {"error": f"drafter failed: {exc}"}
        return {"raw": raw, "attempts": state["attempts"] + 1}

    def route(state: State) -> str:
        retry = state["issues"] and state["attempts"] <= settings.copilot.max_revisions
        return "revise" if retry else END

    g = StateGraph(State)
    for name, fn in [
        ("assemble", assemble),
        ("retrieve", retrieve),
        ("draft", draft),
        ("validate", validate),
        ("revise", revise),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "assemble")
    g.add_edge("assemble", "retrieve")
    g.add_edge("retrieve", "draft")
    g.add_edge("draft", "validate")
    g.add_conditional_edges("validate", route, {"revise": "revise", END: END})
    g.add_edge("revise", "validate")
    return g.compile()


def run_copilot(
    settings: Settings,
    alert_id: str,
    drafter: Drafter | None = None,
    store: bool = True,
    case: Case | None = None,
) -> CopilotResult:
    drafter = drafter or make_drafter(settings.copilot)
    graph = build_graph(settings, drafter, default_knowledge_base())
    start = time.perf_counter()
    initial: State = {"alert_id": alert_id}
    if case is not None:  # reuse an assembled case (evaluation compares drafters on it)
        initial["case"] = case
    state: State = graph.invoke(initial)
    result = CopilotResult(
        alert_id=alert_id,
        drafter=drafter.name,
        draft=state.get("draft"),
        issues=state.get("issues", []),
        attempts=state["attempts"],
        usage=state["usage"],
        seconds=time.perf_counter() - start,
        case=state["case"],
        guidance_ids=[c.id for c in state["guidance"]],
    )
    if store:
        store_draft(settings, result)
    return result


def reidentified(result: CopilotResult) -> dict[str, Any] | None:
    """The draft as the analyst sees it: pseudonyms replaced by real identifiers."""
    if result.draft is None:
        return None
    text = result.case.pseudonyms.reidentify(result.draft.model_dump_json())
    out: dict[str, Any] = json.loads(text)
    return out


def store_draft(settings: Settings, result: CopilotResult) -> None:
    draft = reidentified(result) or {}
    row = {
        "alert_id": result.alert_id,
        "created_at": datetime.now(UTC),
        "status": "pending_review",
        "drafter": result.drafter,
        "prompt_version": PROMPT_VERSION,
        "valid": result.valid,
        "typology": draft.get("typology"),
        "recommendation": draft.get("recommendation"),
        "confidence": draft.get("confidence"),
        "summary": draft.get("summary"),
        "narrative": draft.get("narrative"),
        "indicators": json.dumps(draft.get("indicators", [])),
        "issues": json.dumps(result.issues),
        "attempts": result.attempts,
        "prompt_tokens": result.usage.prompt_tokens,
        "completion_tokens": result.usage.completion_tokens,
        "seconds": result.seconds,
    }
    df = pl.DataFrame([row]).with_columns(pl.col("created_at").cast(pl.Datetime("us", "UTC")))
    write_table(settings, df, "gold", SAR_DRAFTS)
