"""Tests for eval/checker.py and end-to-end demo execution on tasks 01-03."""

from __future__ import annotations

from pathlib import Path

from demo import run_demo
from eval.checker import compare_outputs


def test_checker_normalizes_order_and_float_tolerance(tmp_path: Path) -> None:
    exp = tmp_path / "expected.csv"
    act = tmp_path / "actual.csv"
    exp.write_text("region,total\nNorth,100.0\nSouth,200.5\n", encoding="utf-8")
    # Swapped column order, swapped row order, and tiny float rounding diff.
    act.write_text("total,region\n200.500001,South\n100,North\n", encoding="utf-8")

    res = compare_outputs(act, exp)
    assert res.passed is True


def test_checker_catches_untrimmed_whitespace_and_wrong_values(tmp_path: Path) -> None:
    exp = tmp_path / "expected.csv"
    act = tmp_path / "actual.csv"
    exp.write_text("region,total\nNorth,100.0\n", encoding="utf-8")
    act.write_text("region,total\n North ,100.0\n", encoding="utf-8")

    res = compare_outputs(act, exp)
    assert res.passed is False
    assert "mismatch" in res.reason.lower()


def test_demo_offline_runs_3_tasks_end_to_end() -> None:
    exit_code = run_demo(offline=True)
    assert exit_code == 0
