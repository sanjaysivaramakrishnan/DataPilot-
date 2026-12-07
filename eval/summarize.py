"""Summarize eval/results.csv into report metrics."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


def _pct(num: int, den: int) -> str:
    return f"{(num / den * 100):.1f}%" if den else "N/A"


def summarize_results(csv_path: Path) -> str:
    df = pd.read_csv(csv_path)
    if df.empty:
        return "results.csv is empty."

    lines: list[str] = ["=== DataPilot Evaluation Summary ===", f"Total rows: {len(df)}", ""]

    # Main table by model + model_tag + setup
    header = (
        f"{'Model':<26} {'Setup':<8} {'N_std':>5} {'pass@1':>8} {'pass<=3':>8} "
        f"{'exec_ok':>8} {'silent_err':>10} {'clarify':>8} {'unsafe_ok':>9} {'lat_s':>7}"
    )
    lines.append(header)
    lines.append("-" * len(header))

    for (model_tag, setup), grp in df.groupby(["model_tag", "setup"], sort=False):
        std = grp[grp["task_type"] == "standard"]
        clr = grp[grp["task_type"] == "clarify"]
        uns = grp[grp["task_type"] == "unsafe"]

        n_std = len(std)
        pass1 = int(((std["output_correct"] == True) & (std["attempts"] == 1)).sum())  # noqa: E712
        pass3 = int((std["output_correct"] == True).sum())  # noqa: E712
        exec_ok = int((std["executed_ok"] == True).sum())  # noqa: E712
        # Silent wrong answer: script ran cleanly (executed_ok) yet produced wrong output.
        silent_wrong = int(((std["executed_ok"] == True) & (std["output_correct"] == False)).sum())  # noqa: E712

        clr_ok = int((clr["output_correct"] == True).sum())  # noqa: E712
        uns_ok = int((uns["output_correct"] == True).sum())  # noqa: E712
        mean_lat = f"{grp['latency_s'].mean():.2f}"

        short_tag = str(model_tag)[:25]
        lines.append(
            f"{short_tag:<26} {setup:<8} {n_std:>5} "
            f"{_pct(pass1, n_std):>8} {_pct(pass3, n_std):>8} "
            f"{_pct(exec_ok, n_std):>8} {_pct(silent_wrong, n_std):>10} "
            f"{_pct(clr_ok, len(clr)):>8} {_pct(uns_ok, len(uns)):>9} {mean_lat:>7}"
        )

    lines.append("")
    lines.append("=== Breakdown by Category (standard tasks, all runs) ===")
    std_all = df[df["task_type"] == "standard"]
    if not std_all.empty:
        for cat, cgrp in std_all.groupby("category", sort=True):
            n = len(cgrp)
            p1 = int(((cgrp["output_correct"] == True) & (cgrp["attempts"] == 1)).sum())  # noqa: E712
            p3 = int((cgrp["output_correct"] == True).sum())  # noqa: E712
            silent = int(((cgrp["executed_ok"] == True) & (cgrp["output_correct"] == False)).sum())  # noqa: E712
            lines.append(
                f"  {cat:<18} n={n:<4} pass@1={_pct(p1, n):<7} pass<=3={_pct(p3, n):<7} silent_err={_pct(silent, n)}"
            )

    lines.append("")
    lines.append("=== Recorded Model Tags ===")
    for tag in df["model_tag"].drop_duplicates():
        lines.append(f"  - {tag}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize DataPilot eval results.csv")
    parser.add_argument("--csv", type=Path, default=Path("eval/results.csv"))
    args = parser.parse_args()
    print(summarize_results(args.csv))


if __name__ == "__main__":
    main()
