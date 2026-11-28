"""Small synthetic transaction file in the exact IBM AMLworld ``*_Trans.csv`` layout.

Lets the pipeline, tests and CI run without downloading the real dataset. It also
plants simple laundering patterns (fan-out, cycle) and, on demand, corrupt rows so
that the data contract and the quarantine path are exercised.
"""

from __future__ import annotations

import csv
import random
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
CURRENCIES = ["US Dollar"] * 6 + ["Euro"] * 2 + ["UK Pound", "Yuan", "Rupee", "Bitcoin"]
FORMATS = ["ACH"] * 4 + ["Cheque"] * 3 + ["Credit Card"] * 3 + ["Cash", "Wire", "Reinvestment"]
CORRUPTIONS = ("bad_amount", "bad_currency", "missing_account", "bad_timestamp", "negative")


def _account(rng: random.Random) -> tuple[str, str]:
    return f"{rng.randint(1, 3000):03d}", f"{rng.getrandbits(36):09X}"


def _row(
    ts: datetime,
    src: tuple[str, str],
    dst: tuple[str, str],
    amount: float,
    currency: str,
    fmt: str,
    label: int,
) -> list[str]:
    value = f"{amount:.2f}"
    return [
        ts.strftime("%Y/%m/%d %H:%M"),
        src[0],
        src[1],
        dst[0],
        dst[1],
        value,
        currency,
        value,
        currency,
        fmt,
        str(label),
    ]


def generate(rows: int, seed: int = 42, corrupt_rate: float = 0.0) -> list[list[str]]:
    rng = random.Random(seed)
    accounts = [_account(rng) for _ in range(max(50, rows // 20))]
    start = datetime(2022, 9, 1)
    out: list[list[str]] = []

    while len(out) < rows:
        ts = start + timedelta(minutes=rng.randint(0, 60 * 24 * 10))
        roll = rng.random()
        if roll < 0.004:  # fan-out: one account splits funds to many
            src = rng.choice(accounts)
            for i in range(rng.randint(4, 8)):
                dst = rng.choice(accounts)
                amount = rng.uniform(2_000, 9_500)
                out.append(
                    _row(ts + timedelta(minutes=i * 7), src, dst, amount, "US Dollar", "ACH", 1)
                )
        elif roll < 0.006:  # cycle: funds come back to the origin
            ring = rng.sample(accounts, rng.randint(3, 6))
            amount = rng.uniform(10_000, 50_000)
            for i, src in enumerate(ring):
                dst = ring[(i + 1) % len(ring)]
                amount *= rng.uniform(0.95, 0.99)
                out.append(_row(ts + timedelta(hours=i), src, dst, amount, "Euro", "Wire", 1))
        else:
            src, dst = rng.sample(accounts, 2)
            amount = rng.lognormvariate(6, 1.6)
            out.append(_row(ts, src, dst, amount, rng.choice(CURRENCIES), rng.choice(FORMATS), 0))

    out = out[:rows]
    for row in out:
        if rng.random() < corrupt_rate:
            _corrupt(row, rng.choice(CORRUPTIONS))
    return out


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
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(generate(rows, seed, corrupt_rate))
    return path
