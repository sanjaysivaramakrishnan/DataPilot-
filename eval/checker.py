"""Output comparator for DataPilot evaluation tasks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from pandas.testing import assert_frame_equal

from agent.profiler import load_tables


@dataclass
class CheckResult:
    passed: bool
    reason: str


def _normalize_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize column order and row order for order-independent comparison."""
    out = df.copy()
    out.columns = [str(c) for c in out.columns]
    out = out[sorted(out.columns)]
    if out.empty:
        return out.reset_index(drop=True)

    cols = list(out.columns)
    try:
        out = out.sort_values(by=cols, kind="mergesort", na_position="last")
    except TypeError:
        # Mixed types or unhashable cells (e.g., dicts/lists) fall back to string sort keys.
        out = out.sort_values(
            by=cols,
            kind="mergesort",
            na_position="last",
            key=lambda s: s.astype(str),
        )
    return out.reset_index(drop=True)


def _compare_frames(
    actual_df: pd.DataFrame,
    expected_df: pd.DataFrame,
    rtol: float = 1e-5,
    atol: float = 1e-6,
) -> CheckResult:
    norm_actual = _normalize_dataframe(actual_df)
    norm_expected = _normalize_dataframe(expected_df)

    if list(norm_actual.columns) != list(norm_expected.columns):
        return CheckResult(
            passed=False,
            reason=f"Column mismatch: expected {list(norm_expected.columns)}, got {list(norm_actual.columns)}",
        )
    if len(norm_actual) != len(norm_expected):
        return CheckResult(
            passed=False,
            reason=f"Row count mismatch: expected {len(norm_expected)}, got {len(norm_actual)}",
        )

    try:
        assert_frame_equal(
            norm_actual,
            norm_expected,
            check_dtype=False,
            check_exact=False,
            rtol=rtol,
            atol=atol,
        )
    except AssertionError as exc:
        first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else "DataFrames differ"
        detail = str(exc).strip()
        if len(detail) > 400:
            detail = detail[:397] + "..."
        return CheckResult(passed=False, reason=f"Value mismatch ({first_line}): {detail}")

    return CheckResult(passed=True, reason="Exact match within tolerance")


def compare_outputs(
    actual_path: str | Path,
    expected_path: str | Path,
    rtol: float = 1e-5,
    atol: float = 1e-6,
) -> CheckResult:
    """Compare an actual output file against the expected ground-truth file."""
    actual = Path(actual_path)
    expected = Path(expected_path)

    if not actual.exists():
        return CheckResult(passed=False, reason=f"Missing actual output file: {actual}")
    if not expected.exists():
        return CheckResult(passed=False, reason=f"Missing expected file: {expected}")

    try:
        actual_tables = load_tables(actual)
        expected_tables = load_tables(expected)
    except Exception as exc:
        return CheckResult(passed=False, reason=f"Failed to load output file: {exc}")

    if len(actual_tables) != len(expected_tables):
        return CheckResult(
            passed=False,
            reason=f"Sheet/table count mismatch: expected {len(expected_tables)}, got {len(actual_tables)}",
        )

    for (act_sheet, act_df), (exp_sheet, exp_df) in zip(actual_tables, expected_tables):
        if exp_sheet is not None and act_sheet != exp_sheet:
            return CheckResult(
                passed=False,
                reason=f"Sheet name mismatch: expected '{exp_sheet}', got '{act_sheet}'",
            )
        res = _compare_frames(act_df, exp_df, rtol=rtol, atol=atol)
        if not res.passed:
            prefix = f"[sheet: {exp_sheet}] " if exp_sheet else ""
            return CheckResult(passed=False, reason=f"{prefix}{res.reason}")

    return CheckResult(passed=True, reason="Exact match within tolerance")
