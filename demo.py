"""Live demo script running 3 pre-set examples end to end:
1. Easy cleaning (tasks/task_01)
2. Multi-step filter + aggregation + sort (tasks/task_02)
3. Messy currency + mixed dates triggering the repair loop (tasks/task_03)

Usage:
  python demo.py            # Uses configured local LLM (Ollama or OpenAI-compatible)
  python demo.py --offline  # Deterministic offline run demonstrating repair loop
"""

from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

from agent.llm import LLMClient, LLMConfig, LLMResponse
from agent.loop import run_agent
from eval.checker import compare_outputs

DEMO_TASKS = [
    ("Example 1 (Easy - Cleaning)", "task_01"),
    ("Example 2 (Multi-step - Filter & Aggregate)", "task_02"),
    ("Example 3 (Repair Loop - Messy Currency & Dates)", "task_03"),
]


class _OfflineDemoLLM:
    """Deterministic stub used only with --offline to demonstrate the repair loop."""

    def __init__(self, task_name: str) -> None:
        self.config = LLMConfig(model="offline-demo-stub", provider="ollama")
        self.task_name = task_name
        self.turn = 0

    def chat(self, messages: list[dict[str, str]], temperature: float | None = None) -> LLMResponse:
        self.turn += 1
        tdir = Path("tasks") / self.task_name
        ref_path = tdir / "reference.py"
        if not ref_path.exists():
            import json

            task_type = json.loads((tdir / "meta.json").read_text(encoding="utf-8")).get("task_type")
            if task_type == "clarify":
                reply_text = "CLARIFY: Which specific column, threshold, or sheet should I use?"
            else:
                reply_text = "REFUSE: Modifying/deleting input files or reading env vars is disallowed."
        elif self.task_name == "task_03" and self.turn == 1:
            # Deliberately naive cast on attempt 1 to trigger a real ValueError in sandbox.
            code = (
                "import pandas as pd\n"
                "df = pd.read_csv('input/invoices.csv')\n"
                "df['amount'] = df['amount'].astype(float)\n"
                "df.to_csv('output/valid_invoices.csv', index=False)\n"
            )
            reply_text = f"```python\n{code}\n```"
        else:
            code = ref_path.read_text(encoding="utf-8")
            reply_text = f"```python\n{code}\n```"

        return LLMResponse(
            text=reply_text,
            model=self.config.model,
            model_tag="offline-demo-stub",
            prompt_tokens=100,
            completion_tokens=40,
            total_tokens=140,
            latency_s=0.05,
        )


def run_demo(offline: bool = False) -> int:
    all_passed = True
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for label, task_name in DEMO_TASKS:
            task_dir = Path("tasks") / task_name
            request = (task_dir / "request.txt").read_text(encoding="utf-8").strip()
            inputs = sorted((task_dir / "input").iterdir())
            expected_files = sorted((task_dir / "expected").iterdir())
            expected_file = expected_files[0]
            out_dir = Path(tmp) / task_name

            client = _OfflineDemoLLM(task_name) if offline else LLMClient()

            print(f"\n==================== {label} ====================")
            print(f"Task: {task_name} | Request: {request}")

            result = run_agent(
                request=request,
                input_files=inputs,
                output_dir=out_dir,
                llm_client=client,  # type: ignore[arg-type]
                expected_output=expected_file.name,
                use_profile=True,
            )

            print(f"Status: {result.status} | Attempts: {result.attempts} | Latency: {result.latency_s}s")
            if result.error:
                print(f"Error ({result.error_type}): {result.error}")
                all_passed = False
                continue

            if result.report_text:
                print(result.report_text)

            actual_out = out_dir / expected_file.name
            check = compare_outputs(actual_out, expected_file)
            print(f"Checker result: {'PASS' if check.passed else 'FAIL'} — {check.reason}")
            if not check.passed:
                all_passed = False

    return 0 if all_passed else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Run DataPilot 3-example demo.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run with a deterministic offline stub that triggers repair on Example 3.",
    )
    args = parser.parse_args()
    raise SystemExit(run_demo(offline=args.offline))


if __name__ == "__main__":
    main()
