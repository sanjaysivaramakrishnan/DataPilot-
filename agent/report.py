"""Output validation and human-readable before/after report builder."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from agent.profiler import _to_plain_value, load_tables

PREVIEW_ROWS = 5


@dataclass
class ValidationResult:
    valid: bool
    error: str | None = None
    output_paths: list[Path] = field(default_factory=list)


def validate_outputs(
    output_dir: Path,
    reported_files: list[str],
    expected_output: str | None = None,
) -> ValidationResult:
    """Check that expected output file(s) exist, are non-empty, and parse cleanly."""
    if not reported_files:
        return ValidationResult(
            valid=False,
            error="Script succeeded but produced no files in output/.",
        )

    resolved: list[Path] = []
    for rel in reported_files:
        clean_rel = rel.removeprefix("output/")
        resolved.append(output_dir / clean_rel)

    if expected_output:
        target = output_dir / expected_output
        if not target.exists():
            found = ", ".join(reported_files)
            return ValidationResult(
                valid=False,
                error=f"Expected output file 'output/{expected_output}' was not created (found: {found}).",
            )
        targets_to_check = [target]
    else:
        targets_to_check = resolved

    for path in targets_to_check:
        if path.stat().st_size == 0:
            return ValidationResult(valid=False, error=f"Output file '{path.name}' is empty (0 bytes).")
        if path.suffix.lower() in {".csv", ".xlsx", ".xls", ".json"}:
            try:
                tables = load_tables(path)
                if not tables:
                    return ValidationResult(valid=False, error=f"Output file '{path.name}' contains no tables.")
            except Exception as exc:
                return ValidationResult(valid=False, error=f"Failed to parse output '{path.name}': {exc}")

    return ValidationResult(valid=True, output_paths=resolved)


def _preview_rows(df: pd.DataFrame, limit: int = PREVIEW_ROWS) -> list[dict[str, Any]]:
    return [
        {str(k): _to_plain_value(v) for k, v in row.items()}
        for row in df.head(limit).to_dict(orient="records")
    ]


def _load_first_table(path: Path) -> pd.DataFrame | None:
    if path.suffix.lower() not in {".csv", ".xlsx", ".xls", ".json"}:
        return None
    tables = load_tables(path)
    return tables[0][1] if tables else None


def build_report(input_files: list[Path], output_files: list[Path]) -> dict[str, Any]:
    """Build a summary comparing input datasets to the generated output."""
    in_frames: list[tuple[str, pd.DataFrame]] = []
    for p in input_files:
        df = _load_first_table(p)
        if df is not None:
            in_frames.append((p.name, df))

    out_path = output_files[0]
    out_df = _load_first_table(out_path)

    rows_in = sum(len(df) for _, df in in_frames) if in_frames else None
    rows_out = len(out_df) if out_df is not None else None

    in_cols: dict[str, pd.Series] = {}
    for _, df in in_frames:
        for col in df.columns:
            in_cols.setdefault(str(col), df[col])

    columns_added: list[str] = []
    columns_removed: list[str] = []
    columns_changed: list[str] = []

    if out_df is not None:
        out_col_names = [str(c) for c in out_df.columns]
        columns_added = [c for c in out_col_names if c not in in_cols]
        columns_removed = [c for c in in_cols if c not in out_col_names]

        for col in out_col_names:
            if col not in in_cols:
                continue
            in_series = in_cols[col]
            out_series = out_df[col]
            if str(in_series.dtype) != str(out_series.dtype):
                columns_changed.append(f"{col} (dtype: {in_series.dtype} -> {out_series.dtype})")
            elif int(in_series.isna().sum()) != int(out_series.isna().sum()) or (
                len(in_series) == len(out_series) and not in_series.reset_index(drop=True).equals(out_series.reset_index(drop=True))
            ):
                columns_changed.append(f"{col} (values/nulls modified)")

    before_preview = {name: _preview_rows(df) for name, df in in_frames}
    after_preview = _preview_rows(out_df) if out_df is not None else []

    return {
        "rows_in": rows_in,
        "rows_out": rows_out,
        "columns_added": columns_added,
        "columns_removed": columns_removed,
        "columns_changed": columns_changed,
        "before_preview": before_preview,
        "after_preview": after_preview,
        "output_paths": [str(p) for p in output_files],
    }


def format_report(report: dict[str, Any]) -> str:
    """Format a report dict into a plain-English summary for sanity checking."""
    lines = [
        "=== DataPilot Run Report ===",
        f"Output file(s): {', '.join(report['output_paths'])}",
        f"Rows in -> out: {report['rows_in']} -> {report['rows_out']}",
        f"Columns added:   {report['columns_added'] or 'None'}",
        f"Columns removed: {report['columns_removed'] or 'None'}",
        f"Columns changed: {report['columns_changed'] or 'None'}",
        "",
        "Before preview (up to 5 rows per input):",
    ]
    if not report["before_preview"]:
        lines.append("  (Non-tabular input)")
    else:
        for name, rows in report["before_preview"].items():
            lines.append(f"  [{name}]")
            for idx, row in enumerate(rows, start=1):
                lines.append(f"    {idx}. {row}")

    lines.append("")
    lines.append("After preview (up to 5 rows):")
    for idx, row in enumerate(report["after_preview"], start=1):
        lines.append(f"  {idx}. {row}")
    return "\n".join(lines)
