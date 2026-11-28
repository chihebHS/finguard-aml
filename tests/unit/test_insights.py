"""File validation for the upload screen (no storage needed)."""

from pathlib import Path

from finguard.ingestion.sample import write_sample
from finguard.serving.insights import DIMENSIONS, METRICS, explore_options, validate_file


def test_validate_file_counts_and_rules(tmp_path: Path) -> None:
    path = write_sample(tmp_path / "up_Trans.csv", rows=3_000, seed=8, corrupt_rate=0.02)
    report = validate_file(path)
    assert report["rows"] == 3_000
    assert report["valid"] + report["quarantined"] == 3_000
    assert report["quarantined"] > 0
    assert report["accepted"] is False  # above the 1 % circuit breaker
    assert {e["rule"].split(":")[1] for e in report["errors"]} <= {
        "invalid_type",
        "missing",
        "pattern",
        "invalid_value",
        "below_minimum",
    }
    assert len(report["sample_quarantine"]) <= 8


def test_clean_file_is_accepted(tmp_path: Path) -> None:
    report = validate_file(write_sample(tmp_path / "ok_Trans.csv", rows=1_000, seed=9))
    assert report["accepted"] and report["quarantined"] == 0 and report["period"]


def test_explore_options_cover_all_metrics_and_dimensions() -> None:
    opts = explore_options()
    assert [m["id"] for m in opts["metrics"]] == list(METRICS)
    assert [d["id"] for d in opts["dimensions"]] == list(DIMENSIONS)
