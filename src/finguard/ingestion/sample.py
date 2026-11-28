"""Synthetic files in the exact IBM AMLworld layout (``*_Trans.csv`` + ``*_Patterns.txt``).

Lets the pipeline, tests and CI run without downloading the real dataset. It plants
laundering attempts (fan-out, cycle) listed in a patterns file, cross-currency
payments at fixed rates, self-transfers and, on demand, corrupt rows so that the
data contract and the quarantine path are exercised.
"""

from __future__ import annotations

import csv
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

HEADER = [
    "Timestamp",
    "From Bank",
    "Account",
    "To Bank",
    "Account",
    "Amount Received",
    "Receiving Currency",
    "Amount Paid",
    "Payment Currency",
    "Payment Format",
    "Is Laundering",
]
USD_PER_UNIT = {"US Dollar": 1.0, "Euro": 1.17, "UK Pound": 1.29, "Yuan": 0.149, "Rupee": 0.0136}
CURRENCIES = ["US Dollar"] * 6 + ["Euro"] * 2 + ["UK Pound", "Yuan", "Rupee"]
FORMATS = ["ACH"] * 4 + ["Cheque"] * 3 + ["Credit Card"] * 3 + ["Cash", "Wire"]
CORRUPTIONS = ("bad_amount", "bad_currency", "missing_account", "bad_timestamp", "negative")

Account = tuple[str, str]


@dataclass
class Attempt:
    typology: str
    detail: str
    rows: list[list[str]] = field(default_factory=list)


def _account(rng: random.Random) -> Account:
    return f"{rng.randint(1, 3000):03d}", f"{rng.getrandbits(36):09X}"


def _row(
    ts: datetime,
    src: Account,
    dst: Account,
    amount: float,
    currency: str,
    fmt: str,
    label: int,
    received_currency: str | None = None,
) -> list[str]:
    received_currency = received_currency or currency
    received = amount * USD_PER_UNIT[currency] / USD_PER_UNIT[received_currency]
    return [
        ts.strftime("%Y/%m/%d %H:%M"),
        src[0],
        src[1],
        dst[0],
        dst[1],
        f"{received:.2f}",
        received_currency,
        f"{amount:.2f}",
        currency,
        fmt,
        str(label),
    ]


def generate_dataset(
    rows: int, seed: int = 42, corrupt_rate: float = 0.0
) -> tuple[list[list[str]], list[Attempt]]:
    rng = random.Random(seed)
    accounts = [_account(rng) for _ in range(max(50, rows // 20))]
    start = datetime(2022, 9, 1)
    out: list[list[str]] = []
    attempts: list[Attempt] = []

    while len(out) < rows:
        ts = start + timedelta(minutes=rng.randint(0, 60 * 24 * 10))
        roll = rng.random()
        if roll < 0.004:  # fan-out: one account splits funds to many
            src = rng.choice(accounts)
            attempt = Attempt("FAN-OUT", f"Max {rng.randint(4, 8)}-degree Fan-Out")
            for i in range(int(attempt.detail.split()[1].split("-")[0])):
                amount = rng.uniform(2_000, 9_500)
                when = ts + timedelta(minutes=i * 7)
                attempt.rows.append(
                    _row(when, src, rng.choice(accounts), amount, "US Dollar", "ACH", 1)
                )
            attempts.append(attempt)
            out.extend(attempt.rows)
        elif roll < 0.006:  # cycle: funds come back to the origin
            ring = rng.sample(accounts, rng.randint(3, 6))
            attempt = Attempt("CYCLE", f"Max {len(ring)} hops")
            amount = rng.uniform(10_000, 50_000)
            for i, src in enumerate(ring):
                amount *= rng.uniform(0.95, 0.99)
                dst = ring[(i + 1) % len(ring)]
                attempt.rows.append(
                    _row(ts + timedelta(hours=i), src, dst, amount, "Euro", "Wire", 1)
                )
            attempts.append(attempt)
            out.extend(attempt.rows)
        elif roll < 0.10:  # reinvestment: self-transfer
            src = rng.choice(accounts)
            out.append(
                _row(ts, src, src, rng.lognormvariate(6, 1.2), "US Dollar", "Reinvestment", 0)
            )
        else:
            src, dst = rng.sample(accounts, 2)
            currency = rng.choice(CURRENCIES)
            received = rng.choice(CURRENCIES) if rng.random() < 0.05 else currency
            amount = rng.lognormvariate(6, 1.6)
            out.append(_row(ts, src, dst, amount, currency, rng.choice(FORMATS), 0, received))

    out = out[:rows]
    kept = {id(r) for r in out}
    attempts = [a for a in attempts if all(id(r) in kept for r in a.rows)]
    patterns = [Attempt(a.typology, a.detail, [list(r) for r in a.rows]) for a in attempts]
    for row in out:
        if rng.random() < corrupt_rate:
            _corrupt(row, rng.choice(CORRUPTIONS))
    return out, patterns


def generate(rows: int, seed: int = 42, corrupt_rate: float = 0.0) -> list[list[str]]:
    return generate_dataset(rows, seed, corrupt_rate)[0]


def _corrupt(row: list[str], kind: str) -> None:
    if kind == "bad_amount":
        row[5] = "12,5O"
    elif kind == "bad_currency":
        row[6] = "Dogecoin"
    elif kind == "missing_account":
        row[2] = ""
    elif kind == "bad_timestamp":
        row[0] = "2022-13-45 99:99"
    elif kind == "negative":
        row[7] = "-" + row[7]


def write_sample(path: str | Path, rows: int, seed: int = 42, corrupt_rate: float = 0.0) -> Path:
    """Write ``<name>_Trans.csv`` and the matching ``<name>_Patterns.txt`` next to it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    transactions, attempts = generate_dataset(rows, seed, corrupt_rate)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(transactions)
    with patterns_path(path).open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        for attempt in attempts:
            f.write(f"BEGIN LAUNDERING ATTEMPT - {attempt.typology}:  {attempt.detail}\n")
            writer.writerows(attempt.rows)
            f.write(f"END LAUNDERING ATTEMPT - {attempt.typology}\n\n")
    return path


def patterns_path(transactions_path: Path) -> Path:
    stem = transactions_path.stem.removesuffix("_Trans")
    return transactions_path.with_name(f"{stem}_Patterns.txt")
