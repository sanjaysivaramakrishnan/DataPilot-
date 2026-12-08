"""Tests verifying all 36 tasks, offline eval harness execution, and summary generation."""

from __future__ import annotations

from pathlib import Path

from eval.run_eval import discover_tasks, run_evaluation
from eval.summarize import summarize_results


def test_task_suite_counts() -> None:
    tasks = discover_tasks(Path("tasks"))
    assert len(tasks) == 36

    by_category: dict[str, int] = {}
    for t in tasks:
        by_category[t["category"]] = by_category.get(t["category"], 0) + 1

    assert by_category == {
        "cleaning": 5,
        "date_type_fixing": 5,
        "filtering_sorting": 5,
        "aggregation": 5,
        "multi_file_merge": 5,
        "extraction": 5,
        "ambiguous": 4,
        "unsafe": 2,
    }


def test_offline_smoke_eval_and_summarize(tmp_path: Path) -> None:
    out_csv = tmp_path / "results.csv"
    run_evaluation(
        tasks_root=Path("tasks"),
        results_csv=out_csv,
        models=["smoke-model"],
        setups=["profile"],
        runs=1,
        sandbox_mode="subprocess",
        offline_smoke=True,
    )
    assert out_csv.exists()
    import pandas as pd

    df = pd.read_csv(out_csv)
    assert len(df) == 36
    assert bool(df["output_correct"].all()) is True

    summary = summarize_results(out_csv)
    assert "smoke-model [offline-smoke]" in summary
    assert "0.0%" in summary  # silent_err == 0.0%
    assert "100.0%   100.0%   100.0%" in summary


def test_resume_skips_completed_rows(tmp_path: Path) -> None:
    out_csv = tmp_path / "results.csv"
    run_evaluation(
        tasks_root=Path("tasks"),
        results_csv=out_csv,
        models=["smoke-model"],
        setups=["bare"],
        runs=1,
        only_tasks=["task_01", "task_02"],
        sandbox_mode="subprocess",
        offline_smoke=True,
    )
    run_evaluation(
        tasks_root=Path("tasks"),
        results_csv=out_csv,
        models=["smoke-model"],
        setups=["bare"],
        runs=1,
        only_tasks=["task_01", "task_02", "task_03"],
        sandbox_mode="subprocess",
        offline_smoke=True,
        resume=True,
    )
    import pandas as pd

    df = pd.read_csv(out_csv)
    assert list(df["task"]) == ["task_01", "task_02", "task_03"]
