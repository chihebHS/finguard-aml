"""Assemble a factual, pseudonymised case file for one alert.

The LLM never sees raw data. It receives numbered facts (``[F1]``, ``[F2]``...) built
deterministically from the lakehouse, with account and bank identifiers replaced by
pseudonyms. Facts carry the numbers they state, so the validator can detect invented
amounts. Ground truth (label, typology) is kept aside for evaluation only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import polars as pl

from finguard.common.config import Settings
from finguard.common.lake import scan_table
from finguard.serving.scoring import ALERTS

RAW_ACCOUNT = re.compile(r"\b\d{2,5}:[0-9A-F]{6,}\b|\b[0-9A-F]{9}\b")


@dataclass
class Fact:
    id: str
    text: str
    numbers: list[float] = field(default_factory=list)


class Pseudonymizer:
    """Stable, reversible pseudonyms for accounts (ACCOUNT_A...) and banks (BANK_1...)."""

    def __init__(self) -> None:
        self.accounts: dict[str, str] = {}
        self.banks: dict[str, str] = {}

    @staticmethod
    def _letters(n: int) -> str:
        out = ""
        n += 1
        while n:
            n, r = divmod(n - 1, 26)
            out = chr(65 + r) + out
        return out

    def account(self, account_id: str) -> str:
        if account_id not in self.accounts:
            self.accounts[account_id] = f"ACCOUNT_{self._letters(len(self.accounts))}"
        return self.accounts[account_id]

    def bank(self, bank_id: str) -> str:
        if bank_id not in self.banks:
            self.banks[bank_id] = f"BANK_{len(self.banks) + 1}"
        return self.banks[bank_id]

    def reidentify(self, text: str) -> str:
        for real, alias in sorted(
            {**self.accounts, **self.banks}.items(), key=lambda kv: -len(kv[1])
        ):
            text = re.sub(rf"\b{alias}\b", real, text)
        return text


@dataclass
class Case:
    alert_id: str
    tx_id: str
    day: date
    facts: list[Fact]
    typology_hints: list[str]
    reasons: list[dict[str, Any]]
    pseudonyms: Pseudonymizer
    ground_truth: dict[str, Any] = field(default_factory=dict)

    def facts_block(self) -> str:
        return "\n".join(f"[{f.id}] {f.text}" for f in self.facts)

    @property
    def known_numbers(self) -> list[float]:
        return [n for f in self.facts for n in f.numbers]


def _usd(x: float) -> str:
    return f"{x:,.2f} USD"


def _gap(minutes: float | None) -> str | None:
    if minutes is None:
        return None
    if minutes >= 1440:
        return f"{minutes / 1440:.1f} days"
    if minutes >= 60:
        return f"{minutes / 60:.1f} hours"
    return f"{minutes:.0f} minutes"


def typology_hints(f: dict[str, Any], related_out: int, related_in: int) -> list[str]:
    """Deterministic pattern hints from features; the drafter may confirm or reject them."""
    hints = []
    if (f["snd_new_out_edges_24h"] or 0) >= 2 or related_out >= 3:
        hints.append("fan-out")
    if (f["rcv_new_in_edges_24h"] or 0) >= 2 or related_in >= 3:
        hints.append("fan-in")
    if f["is_reciprocal_edge"]:
        hints.append("cycle")
    if (f["snd_in_usd_24h"] or 0) >= 0.5 * (f["amount_paid_usd"] or 0) > 0:
        hints.append("pass-through")
    gap = f["snd_min_since_prev_same_dir"]
    if gap is not None and 6.5 * 1440 <= gap <= 7.5 * 1440:
        hints.append("weekly-recurring")
    elif gap is not None and gap > 3 * 1440:
        hints.append("dormant-reactivation")
    return hints


def build_case(settings: Settings, alert_id: str) -> Case:
    alert = scan_table(settings, "gold", ALERTS).filter(pl.col("alert_id") == alert_id).collect()
    if alert.is_empty():
        raise KeyError(f"alert {alert_id} not found")
    a = alert.row(0, named=True)
    day: date = a["tx_date"]
    feats = (
        scan_table(settings, "gold", "tx_features")
        .filter((pl.col("tx_date") == day) & (pl.col("tx_id") == a["tx_id"]))
        .collect()
        .row(0, named=True)
    )
    # One scan of the surrounding days: the alerted payment plus both parties' activity.
    sender, receiver = a["from_account_id"], a["to_account_id"]
    window = (
        scan_table(settings, "silver", "transactions")
        .filter(
            pl.col("tx_date").is_between(day - timedelta(days=3), day + timedelta(days=2))
            & (
                (pl.col("from_account_id") == sender)
                | (pl.col("to_account_id") == receiver)
                | (pl.col("tx_id") == a["tx_id"])
            )
        )
        .collect()
    )
    tx = window.filter(pl.col("tx_id") == a["tx_id"]).row(0, named=True)
    ts: datetime = tx["timestamp"]
    others = window.filter(
        (pl.col("tx_id") != tx["tx_id"])
        & ((pl.col("timestamp") - ts).abs() <= timedelta(hours=48))
        & ~pl.col("is_self_transfer")
    ).sort("timestamp")
    related_out = others.filter(pl.col("from_account_id") == sender)
    related_in = others.filter(pl.col("to_account_id") == receiver)

    p = Pseudonymizer()
    snd, rcv = p.account(tx["from_account_id"]), p.account(tx["to_account_id"])
    b1, b2 = p.bank(tx["from_bank"]), p.bank(tx["to_bank"])
    amount, usd = float(tx["amount_paid"]), float(tx["amount_paid_usd"])
    facts = [
        Fact(
            "F1",
            f"On {ts:%Y-%m-%d %H:%M}, {snd} ({b1}) paid {amount:,.2f} {tx['payment_currency']} "
            f"({_usd(usd)}) to {rcv} ({b2}) by {tx['payment_format']}; the receiver got "
            f"{float(tx['amount_received']):,.2f} {tx['receiving_currency']}.",
            [amount, usd, float(tx["amount_received"])],
        ),
        Fact(
            "F2",
            f"In the 24 hours before, {snd} made {feats['snd_out_count_24h']} outgoing payments "
            f"totalling {_usd(feats['snd_out_usd_24h'])}, {feats['snd_new_out_edges_24h']} of them "
            f"to first-time counterparties, and received {feats['snd_in_count_24h']} payments "
            f"totalling {_usd(feats['snd_in_usd_24h'])}.",
            [feats["snd_out_usd_24h"], feats["snd_in_usd_24h"]],
        ),
        Fact(
            "F3",
            f"This was the first payment from {snd} to {rcv}."
            if feats["is_new_edge"]
            else f"{snd} had paid {rcv} {feats['edge_prior_count']} times before.",
        ),
        Fact(
            "F4",
            f"In the 24 hours before, {rcv} received {feats['rcv_in_count_24h']} payments "
            f"totalling {_usd(feats['rcv_in_usd_24h'])} from {feats['rcv_new_in_edges_24h']} "
            f"first-time senders, and sent {feats['rcv_out_count_24h']} payments.",
            [feats["rcv_in_usd_24h"]],
        ),
    ]
    mean = feats["snd_mean_usd_same_dir"]
    if mean and mean == mean and mean > 0:  # not NaN
        facts.append(
            Fact(
                "F5",
                f"The amount is {usd / mean:.1f} times {snd}'s average outgoing payment "
                f"({_usd(mean)}) over its observed history.",
                [mean, round(usd / mean, 1)],
            )
        )
    gap = _gap(feats["snd_min_since_prev_same_dir"])
    facts.append(
        Fact(
            f"F{len(facts) + 1}",
            f"{snd}'s previous outgoing payment was {gap} earlier."
            if gap
            else f"This is the first outgoing payment observed for {snd}.",
        )
    )
    if feats["is_reciprocal_edge"]:
        facts.append(Fact(f"F{len(facts) + 1}", f"{rcv} had previously sent money to {snd}."))
    if tx["is_cross_currency"]:
        facts.append(
            Fact(
                f"F{len(facts) + 1}",
                f"The payment involved a currency conversion from {tx['payment_currency']} "
                f"to {tx['receiving_currency']}.",
            )
        )

    for label, rows, own, other in (
        ("outgoing", related_out, snd, "to_account_id"),
        ("incoming", related_in, rcv, "from_account_id"),
    ):
        if rows.is_empty():
            continue
        top = rows.sort("amount_paid_usd", descending=True).head(6).sort("timestamp")
        lines = "; ".join(
            f"{r['timestamp']:%Y-%m-%d %H:%M} {p.account(r[other])} {_usd(r['amount_paid_usd'])} "
            f"{r['payment_format']}"
            for r in top.iter_rows(named=True)
        )
        total = float(rows["amount_paid_usd"].sum())
        direction = "sent to" if label == "outgoing" else "received from"
        facts.append(
            Fact(
                f"F{len(facts) + 1}",
                f"Within 48 hours of the alert, {own} {direction} {rows[other].n_unique()} "
                f"counterparties in {rows.height} {label} payments totalling {_usd(total)}. "
                f"Largest: {lines}.",
                [total, *top["amount_paid_usd"].to_list()],
            )
        )

    reasons = json.loads(a["reasons"])
    facts.append(
        Fact(
            f"F{len(facts) + 1}",
            "Alert drivers (model explanation, not evidence): "
            + ", ".join(r["feature"] for r in reasons)
            + f". Alert rank {a['rank']} of the day.",
        )
    )

    return Case(
        alert_id=alert_id,
        tx_id=a["tx_id"],
        day=day,
        facts=facts,
        typology_hints=typology_hints(
            feats, related_out["to_account_id"].n_unique(), related_in["from_account_id"].n_unique()
        ),
        reasons=reasons,
        pseudonyms=p,
        ground_truth={"is_laundering": bool(tx["is_laundering"]), "typology": tx["typology"]},
    )
