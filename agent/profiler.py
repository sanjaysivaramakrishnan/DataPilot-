"""Compact dataset profiler for CSV, XLSX, and JSON inputs.

Extracts schema metadata, null counts, low-cardinality value previews, and
5 sample rows so the LLM never sees the full dataset.
"""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# Cap distinct-value inspection and cell length to keep prompts small and
# prevent high-cardinality or free-text fields from leaking full data.
LOW_CARDINALITY_THRESHOLD = 10
MAX_DISTINCT_VALUES = 5
MAX_SAMPLE_ROWS = 5
MAX_CELL_CHARS = 80


def load_tables(path: str | Path) -> list[tuple[str | None, pd.DataFrame]]:
    """Load one or more (sheet_name, DataFrame) pairs from CSV, XLSX, or JSON."""
    file_path = Path(path)
    suffix = file_path.suffix.lower()

    if suffix == ".csv":
        return [(None, pd.read_csv(file_path))]
    if suffix in {".xlsx", ".xls"}:
        # Read every sheet so multi-tab workbooks expose their full schema.
        sheets = pd.read_excel(file_path, sheet_name=None)
        return [(str(name), df) for name, df in sheets.items()]
    if suffix == ".json":
        try:
            return [(None, pd.read_json(file_path))]
        except ValueError:
            # Fallback for nested JSON dicts/arrays that pd.read_json rejects directly.
            with file_path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            return [(None, pd.json_normalize(raw))]

    raise ValueError(f"Unsupported file format: {suffix} ({file_path.name})")


def _to_plain_value(value: Any, limit: int = MAX_CELL_CHARS) -> Any:
    """Convert numpy/pandas scalars to plain Python values and truncate long text."""
    if value is None:
        return None
    # Guard against container values (lists/dicts from JSON) where pd.isna returns an array.
    if not isinstance(value, (list, dict, tuple, set)) and pd.isna(value):
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, str):
        return value[: limit - 3] + "..." if len(value) > limit else value
    if isinstance(value, (list, dict, tuple, set)):
        text = str(value)
        return text[: limit - 3] + "..." if len(text) > limit else value
    return value


def _safe_distinct_values(series: pd.Series) -> list[Any] | None:
    """Return up to MAX_DISTINCT_VALUES if column is low-cardinality, else None."""
    try:
        non_null = series.dropna()
        if non_null.empty:
            return []
        if non_null.nunique() <= LOW_CARDINALITY_THRESHOLD:
            return [_to_plain_value(v) for v in non_null.unique()[:MAX_DISTINCT_VALUES]]
    except TypeError:
        # Unhashable objects (e.g., lists/dicts from JSON) cannot be counted via nunique.
        return None
    return None


def _profile_dataframe(
    df: pd.DataFrame, file_name: str, sheet_name: str | None = None
) -> dict[str, Any]:
    columns_info: list[dict[str, Any]] = []
    for col in df.columns:
        series = df[col]
        col_entry: dict[str, Any] = {
            "name": str(col),
            "dtype": str(series.dtype),
            "null_count": int(series.isna().sum()),
        }
        distinct = _safe_distinct_values(series)
        if distinct is not None:
            col_entry["sample_distinct_values"] = distinct
        columns_info.append(col_entry)

    sample_rows = [
        {str(k): _to_plain_value(v) for k, v in row.items()}
        for row in df.head(MAX_SAMPLE_ROWS).to_dict(orient="records")
    ]

    return {
        "file_name": file_name,
        "sheet_name": sheet_name,
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "columns": columns_info,
        "sample_rows": sample_rows,
    }


def profile_file(path: str | Path) -> dict[str, Any]:
    """Return a compact metadata dictionary describing every table/sheet in a file."""
    file_path = Path(path)
    tables = [
        _profile_dataframe(df, file_path.name, sheet_name=sheet_name)
        for sheet_name, df in load_tables(file_path)
    ]
    return {"file_name": file_path.name, "tables": tables}


def format_profile(profile: dict[str, Any]) -> str:
    """Format a profile dictionary as a readable, token-efficient text block."""
    blocks: list[str] = []
    for table in profile["tables"]:
        header = f"File: {table['file_name']}"
        if table["sheet_name"] is not None:
            header += f" (sheet: {table['sheet_name']})"
        lines = [
            header,
            f"Shape: {table['row_count']} rows x {table['column_count']} columns",
            "Columns:",
        ]
        for col in table["columns"]:
            col_line = f"  - {col['name']} ({col['dtype']}), nulls={col['null_count']}"
            if "sample_distinct_values" in col:
                col_line += f", distinct_sample={col['sample_distinct_values']}"
            lines.append(col_line)

        lines.append(f"Sample rows (first {len(table['sample_rows'])}):")
        for idx, row in enumerate(table["sample_rows"], start=1):
            lines.append(f"  {idx}. {row}")
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks)


def profile_inputs(paths: list[str | Path]) -> str:
    """Profile one or more input files into a single prompt-ready string."""
    return "\n\n".join(format_profile(profile_file(p)) for p in paths)


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m agent.profiler <file1> [file2 ...]")
        sys.exit(1)
    print(profile_inputs(sys.argv[1:]))
