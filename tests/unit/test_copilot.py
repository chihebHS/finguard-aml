"""Copilot guardrails without any LLM or storage: pseudonyms, retrieval, validator, graph."""

from datetime import date
from typing import Any

import pytest

from finguard.copilot.case import Case, Fact, Pseudonymizer, typology_hints
from finguard.copilot.draft import TemplateDrafter, validate_draft
from finguard.copilot.knowledge import default_knowledge_base, load_chunks
from finguard.copilot.llm import Usage


def make_case() -> Case:
    p = Pseudonymizer()
    a, b = p.account("070:100428660"), p.account("012:80011F990")
    p.bank("070")
    facts = [
        Fact("F1", f"On 2022-09-09 21:05, {a} paid 18,867.61 USD to {b} by ACH.", [18867.61]),
        Fact(
            "F2",
            f"In the 24 hours before, {a} made 6 payments totalling 76,162.60 USD.",
            [76162.60],
        ),
        Fact("F3", f"This was the first payment from {a} to {b}."),
        Fact("F4", "Alert drivers (model explanation, not evidence): payment_format."),
    ]
    return Case("ALT-x:1", "x:1", date(2022, 9, 9), facts, ["fan-out"], [], p)


def good_draft(**override: Any) -> dict[str, Any]:
    d = {
        "summary": "ACCOUNT_A paid a first-time counterparty after a burst of payments [F1][F3].",
        "typology": "FAN-OUT",
        "narrative": (
            "On 2022-09-09 21:05, ACCOUNT_A paid 18,867.61 USD to ACCOUNT_B by ACH [F1]. In the "
            "24 hours before it made 6 payments totalling 76,162.60 USD [F2], consistent with "
            "fan-out [K:typology-fan-out]."
        ),
        "indicators": [{"text": "Many recent outgoing payments", "facts": ["F2"]}],
        "recommendation": "escalate",
        "confidence": "medium",
    }
    d.update(override)
    return d


KB_IDS = {"typology-fan-out", "sar-narrative", "false-positives"}


def test_pseudonyms_are_stable_and_reversible() -> None:
    p = Pseudonymizer()
    assert p.account("070:1") == "ACCOUNT_A"
    assert p.account("071:2") == "ACCOUNT_B"
    assert p.account("070:1") == "ACCOUNT_A"
    assert p.bank("070") == "BANK_1"
    assert p.reidentify("ACCOUNT_B paid ACCOUNT_A at BANK_1") == "071:2 paid 070:1 at 070"


def test_many_pseudonyms_roll_over_letters() -> None:
    p = Pseudonymizer()
    names = [p.account(str(i)) for i in range(28)]
    assert names[25] == "ACCOUNT_Z" and names[26] == "ACCOUNT_AA"


def test_valid_draft_passes() -> None:
    draft, issues = validate_draft(good_draft(), make_case(), KB_IDS)
    assert draft is not None and issues == []


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        (
            {"narrative": good_draft()["narrative"].replace("76,162.60", "99,999.00")},
            "amounts not found",
        ),
        ({"narrative": good_draft()["narrative"] + " See [F9]."}, "unknown fact ids"),
        ({"narrative": good_draft()["narrative"] + " [K:made-up]"}, "unknown guidance"),
        ({"summary": "Account 070:100428660 sent funds [F1]."}, "raw account identifier"),
        (
            {"narrative": "ACCOUNT_A made a payment that looks unusual overall, see [F1] only."},
            "at least two facts",
        ),
    ],
)
def test_validator_catches_problems(override: dict[str, Any], expected: str) -> None:
    _, issues = validate_draft(good_draft(**override), make_case(), KB_IDS)
    assert any(expected in i for i in issues), issues


def test_schema_errors_are_reported() -> None:
    draft, issues = validate_draft(good_draft(typology="MONEY-MULE"), make_case(), KB_IDS)
    assert draft is None and any("typology" in i for i in issues)


def test_template_drafter_output_is_valid() -> None:
    case = make_case()
    kb = default_knowledge_base()
    raw, usage = TemplateDrafter().draft(case, list(kb.chunks))
    draft, issues = validate_draft(raw, case, {c.id for c in kb.chunks})
    assert issues == [] and draft is not None and draft.typology == "FAN-OUT"
    assert usage == Usage()


def test_typology_hints() -> None:
    base = {
        "snd_new_out_edges_24h": 0,
        "rcv_new_in_edges_24h": 0,
        "is_reciprocal_edge": False,
        "snd_in_usd_24h": 0.0,
        "amount_paid_usd": 100.0,
        "snd_min_since_prev_same_dir": 10.0,
    }
    assert typology_hints(base, 0, 0) == []
    assert typology_hints({**base, "snd_new_out_edges_24h": 3}, 0, 0) == ["fan-out"]
    assert "weekly-recurring" in typology_hints(
        {**base, "snd_min_since_prev_same_dir": 7 * 1440}, 0, 0
    )
    assert "cycle" in typology_hints({**base, "is_reciprocal_edge": True}, 0, 0)


def test_knowledge_base_retrieval() -> None:
    chunks = load_chunks()
    assert {"typology-fan-out", "sar-narrative", "false-positives"} <= {c.id for c in chunks}
    top = default_knowledge_base().search("funds returned to the origin through a chain", k=2)
    assert top[0][0].id == "typology-cycle"


def test_unicode_hyphenated_dates_are_not_amounts() -> None:
    narrative = good_draft()["narrative"].replace("2022-09-09", "2022\u201109\u201109")
    _, issues = validate_draft(good_draft(narrative=narrative), make_case(), KB_IDS)
    assert issues == []


def test_drafter_failure_is_reported_as_such() -> None:
    draft, issues = validate_draft({"error": "drafter failed: 429 rate limit"}, make_case(), KB_IDS)
    assert draft is None
    assert issues == ["drafter error: drafter failed: 429 rate limit"]
