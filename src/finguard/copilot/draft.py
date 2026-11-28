"""SAR draft schema, prompts, drafters (LLM and template baseline) and the validator.

The validator is deterministic and runs on every draft. It checks that the output
matches the schema, that cited facts and guidance exist, that no amount was invented,
and that no raw identifier leaked. Failed drafts go back to the drafter with the list
of issues (one revision by default).
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from finguard.common.config import CopilotSettings
from finguard.copilot.case import RAW_ACCOUNT, Case
from finguard.copilot.knowledge import Chunk
from finguard.copilot.llm import ChatClient, Usage

# sar-v1: benign rule too permissive (6 of 16 laundering cases closed as benign).
# sar-v2: benign requires positive evidence; structural red flags mean escalation.
PROMPT_VERSION = "sar-v2"
TYPOLOGIES = (
    "FAN-OUT",
    "FAN-IN",
    "CYCLE",
    "SCATTER-GATHER",
    "GATHER-SCATTER",
    "STACK",
    "BIPARTITE",
    "RANDOM",
    "BENIGN",
)
Typology = Literal[
    "FAN-OUT",
    "FAN-IN",
    "CYCLE",
    "SCATTER-GATHER",
    "GATHER-SCATTER",
    "STACK",
    "BIPARTITE",
    "RANDOM",
    "BENIGN",
]
Recommendation = Literal["close", "request_information", "escalate", "file_sar"]


class Indicator(BaseModel):
    text: str = Field(min_length=5)
    facts: list[str] = Field(min_length=1)


class SarDraft(BaseModel):
    summary: str = Field(min_length=10, max_length=600)
    typology: Typology
    narrative: str = Field(min_length=50, max_length=4000)
    indicators: list[Indicator] = Field(min_length=1, max_length=8)
    recommendation: Recommendation
    confidence: Literal["low", "medium", "high"]


SYSTEM = f"""You are an AML investigations assistant drafting a suspicious activity report
(SAR) narrative for a human analyst, who will review and edit it. Rules:
1. Use ONLY the numbered facts provided. After every factual statement, cite the fact ids
   in square brackets, e.g. [F1] or [F2][F5]. Never state an amount, count or date that is
   not in the facts.
2. When you rely on guidance, cite it as [K:<id>] using only the guidance ids provided.
3. Keep the pseudonyms (ACCOUNT_A, BANK_1...) exactly as written. Do not invent names.
4. The "alert drivers" fact is a model explanation, not evidence: describe the
   underlying behaviour instead of the model.
5. Context: alerts are the 0.5 % riskiest payments of the day. Choose typology "BENIGN"
   and recommend "close" ONLY if a fact positively supports a benign explanation (a
   weekly-recurring hint, or a long-standing relationship with many prior payments and
   no other red flag). Absence of evidence is not evidence of innocence.
6. Recommend "escalate" (or "file_sar" when several red flags corroborate each other)
   when facts show first-time counterparties, bursts of payments, many counterparties,
   pass-through of recently received funds, reciprocal flows or currency conversion.
   Use "request_information" only when the facts show a single weak indicator.
7. Typology: fan-out = one sender, many receivers; fan-in = many senders, one receiver;
   gather-scatter / scatter-gather = both around a hub; cycle = funds return to origin;
   choose RANDOM when red flags exist but no shape is visible.
8. Be factual and neutral; mark hypotheses ("consistent with", "may indicate").
Return a JSON object with exactly these keys:
  "summary": one or two sentences,
  "typology": one of {list(TYPOLOGIES)},
  "narrative": chronological narrative (who, what, when, where, why suspicious) with citations,
  "indicators": list of {{"text": ..., "facts": ["F1", ...]}},
  "recommendation": one of ["close", "request_information", "escalate", "file_sar"],
  "confidence": one of ["low", "medium", "high"].
Prompt version: {PROMPT_VERSION}."""


def user_prompt(case: Case, guidance: list[Chunk]) -> str:
    hints = ", ".join(case.typology_hints) or "none"
    docs = "\n".join(f"[K:{c.id}] {c.title}: {c.text}" for c in guidance)
    return (
        f"Alert {case.alert_id} (business day {case.day}).\n\nFACTS:\n{case.facts_block()}\n\n"
        f"PATTERN HINTS from deterministic rules (may be wrong): {hints}\n\nGUIDANCE:\n{docs}"
    )


# --- validation -----------------------------------------------------------------------

_FACT_REF = re.compile(r"\[F(\d+)\]")
_KB_REF = re.compile(r"\[K:([a-z0-9-]+)\]")
_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?|\b\d{1,2}:\d{2}\b")
_NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")


_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})


def _numbers(text: str) -> list[float]:
    text = text.translate(_DASHES)  # LLMs often write dates with Unicode hyphens
    text = _FACT_REF.sub(" ", _DATETIME.sub(" ", text))
    # identifiers are not amounts: pseudonyms, alert and transaction ids
    text = re.sub(r"ACCOUNT_[A-Z]+|BANK_\d+|ALT-\S+|\w+_Trans:\d+", " ", text)
    return [float(n.replace(",", "")) for n in _NUMBER.findall(text)]


def _supported(value: float, known: list[float]) -> bool:
    return any(abs(value - k) <= max(0.01, 0.005 * abs(k)) for k in known)


def validate_draft(
    raw: dict[str, Any], case: Case, guidance_ids: set[str]
) -> tuple[SarDraft | None, list[str]]:
    if "error" in raw and len(raw) == 1:  # drafter failure (outage, quota): say so plainly
        return None, [f"drafter error: {str(raw['error'])[:300]}"]
    try:
        draft = SarDraft.model_validate(raw)
    except ValidationError as exc:
        return None, [f"schema: {e['loc']} {e['msg']}" for e in exc.errors()]

    issues: list[str] = []
    fact_ids = {f.id for f in case.facts}
    texts = [draft.summary, draft.narrative, *(i.text for i in draft.indicators)]
    cited = {f"F{n}" for t in texts for n in _FACT_REF.findall(t)}
    cited |= {f for i in draft.indicators for f in i.facts}
    if unknown := sorted(cited - fact_ids):
        issues.append(f"unknown fact ids cited: {unknown}")
    if len({f"F{n}" for n in _FACT_REF.findall(draft.narrative)}) < 2:
        issues.append("narrative must cite at least two facts")
    kb = {k for t in texts for k in _KB_REF.findall(t)}
    if unknown_kb := sorted(kb - guidance_ids):
        issues.append(f"unknown guidance ids cited: {unknown_kb}")
    known = case.known_numbers
    unsupported = sorted(
        {n for t in texts for n in _numbers(t) if n >= 100 and not _supported(n, known)}
    )
    if unsupported:
        issues.append(f"amounts not found in the facts: {unsupported[:5]}")
    if any(RAW_ACCOUNT.search(t) for t in texts):
        issues.append("raw account identifier in output")
    return draft, issues


# --- drafters ---------------------------------------------------------------------------


class Drafter(Protocol):
    name: str

    def draft(self, case: Case, guidance: list[Chunk]) -> tuple[dict[str, Any], Usage]: ...

    def revise(
        self, case: Case, guidance: list[Chunk], previous: dict[str, Any], issues: list[str]
    ) -> tuple[dict[str, Any], Usage]: ...


class LlmDrafter:
    def __init__(self, settings: CopilotSettings) -> None:
        self.client = ChatClient(settings)
        self.name = f"llm:{settings.model}"

    def draft(self, case: Case, guidance: list[Chunk]) -> tuple[dict[str, Any], Usage]:
        r = self.client.json(SYSTEM, user_prompt(case, guidance))
        return r.content, r.usage

    def revise(
        self, case: Case, guidance: list[Chunk], previous: dict[str, Any], issues: list[str]
    ) -> tuple[dict[str, Any], Usage]:
        feedback = (
            f"{user_prompt(case, guidance)}\n\nYOUR PREVIOUS DRAFT:\n{json.dumps(previous)}\n\n"
            "A validator rejected it for these reasons; return a corrected JSON draft:\n- "
            + "\n- ".join(issues)
        )
        r = self.client.json(SYSTEM, feedback)
        return r.content, r.usage


HINT_TO_TYPOLOGY = {"fan-out": "FAN-OUT", "fan-in": "FAN-IN", "cycle": "CYCLE"}


class TemplateDrafter:
    """Deterministic baseline: rule-based typology and a narrative assembled from facts."""

    name = "template-v1"

    def draft(self, case: Case, guidance: list[Chunk]) -> tuple[dict[str, Any], Usage]:
        hints = case.typology_hints
        structural = [HINT_TO_TYPOLOGY[h] for h in hints if h in HINT_TO_TYPOLOGY]
        if {"fan-out", "fan-in"} <= set(hints):
            typology, recommendation = "GATHER-SCATTER", "escalate"
        elif structural:
            typology, recommendation = structural[0], "escalate"
        elif "weekly-recurring" in hints:
            typology, recommendation = "BENIGN", "close"
        else:
            typology, recommendation = "RANDOM", "request_information"
        kb_id = {"BENIGN": "false-positives"}.get(typology, f"typology-{typology.lower()}")
        kb = f" [K:{kb_id}]" if kb_id in {c.id for c in guidance} else ""
        body = " ".join(f"{f.text} [{f.id}]" for f in case.facts[:-1])
        narrative = (
            f"{body} Taken together, the activity is consistent with the {typology} pattern"
            f"{kb}. Recommended action: {recommendation.replace('_', ' ')}."
        )
        return {
            "summary": f"Alert {case.alert_id}: activity consistent with {typology} [F1].",
            "typology": typology,
            "narrative": narrative,
            "indicators": [{"text": f"Pattern hint: {h}", "facts": ["F2"]} for h in hints]
            or [{"text": "Unusual payment flagged by monitoring", "facts": ["F1"]}],
            "recommendation": recommendation,
            "confidence": "medium" if structural else "low",
        }, Usage()

    def revise(
        self, case: Case, guidance: list[Chunk], previous: dict[str, Any], issues: list[str]
    ) -> tuple[dict[str, Any], Usage]:
        return previous, Usage()


def make_drafter(settings: CopilotSettings) -> Drafter:
    return LlmDrafter(settings) if settings.enabled else TemplateDrafter()
