"""Drift metrics, alert budget and JSON safety of explanations."""

import json

import numpy as np
import polars as pl
import pytest

from finguard.monitoring.drift import (
    EXPECTED_DRIFT,
    feature_drift,
    psi_categorical,
    psi_numeric,
    psi_status,
)
from finguard.serving.model import _jsonable
from finguard.serving.scoring import alerts_for_budget

rng = np.random.default_rng(0)


def test_psi_is_zero_for_identical_distributions() -> None:
    x = rng.normal(size=50_000)
    assert psi_numeric(x, x) == pytest.approx(0.0, abs=1e-9)


def test_psi_grows_with_shift() -> None:
    ref = rng.normal(size=50_000)
    small = psi_numeric(ref, rng.normal(0.1, 1, 50_000))
    large = psi_numeric(ref, rng.normal(1.0, 1, 50_000))
    assert small < 0.1 < 0.25 < large
    assert psi_status(small) == "stable"
    assert psi_status(large) == "significant"


def test_tail_bins_catch_a_shift_in_the_top_percent() -> None:
    """The 2022-09-09 case: identical bulk, inflated top tail."""
    ref = rng.beta(0.2, 50, 200_000)
    cur = ref.copy()
    cur[rng.choice(cur.size, 10_000, replace=False)] = rng.uniform(0.3, 0.9, 10_000)
    deciles = psi_numeric(ref, cur)
    tail = psi_numeric(ref, cur, quantiles=(0.5, 0.9, 0.95, 0.99, 0.995, 0.999))
    assert tail > 2 * deciles


def test_missing_values_are_their_own_bin() -> None:
    ref = rng.normal(size=10_000)
    cur = ref.copy()
    cur[:3_000] = np.nan
    assert psi_numeric(ref, cur) > 0.25


def test_categorical_psi_handles_new_categories() -> None:
    ref = pl.Series("fmt", ["ACH"] * 50 + ["Wire"] * 50)
    cur = pl.Series("fmt", ["ACH"] * 50 + ["Bitcoin"] * 50)
    assert psi_categorical(ref, cur) > 0.25


def test_feature_drift_flags_expected_drift() -> None:
    ref = pl.DataFrame({"weekday": [1, 2, 3] * 1000, "log_amount_usd": rng.normal(size=3000)})
    cur = pl.DataFrame({"weekday": [5] * 3000, "log_amount_usd": rng.normal(size=3000)})
    out = feature_drift(ref, cur, ["weekday", "log_amount_usd"])
    row = out.filter(pl.col("feature") == "weekday").row(0, named=True)
    assert row["status"] == "significant" and row["expected_drift"] is True
    assert "weekday" in EXPECTED_DRIFT


def test_alert_budget() -> None:
    assert alerts_for_budget(654_467, 0.005) == 3_272
    assert alerts_for_budget(10, 0.005) == 1
    assert alerts_for_budget(0, 0.005) == 0


@pytest.mark.parametrize("value", [np.float32("nan"), float("inf"), np.float64("-inf"), None])
def test_non_finite_values_become_null(value: object) -> None:
    assert _jsonable(value) is None
    json.dumps({"v": _jsonable(value)}, allow_nan=False)


def test_numpy_scalars_are_unwrapped() -> None:
    assert _jsonable(np.float32(1.5)) == 1.5
    assert _jsonable(np.int64(3)) == 3
    assert _jsonable("ACH") == "ACH"
