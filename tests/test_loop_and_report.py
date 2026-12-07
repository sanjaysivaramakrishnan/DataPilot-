"""End-to-end tests for the DataPilot loop, repair retries, clarify/refuse, and reporting."""

from __future__ import annotations

from pathlib import Path

from agent.llm import LLMConfig, LLMResponse
from agent.loop import run_agent


class _StubLLM:
    def __init__(self, replies: list[str]) -> None:
        self.config = LLMConfig(model="stub-coder", provider="ollama")
        self._replies = list(replies)
        self.calls: list[list[dict[str, str]]] = []

    def chat(self, messages: list[dict[str, str]], temperature: float | None = None) -> LLMResponse:
        self.calls.append(list(messages))
        text = self._replies.pop(0)
        return LLMResponse(
            text=text,
            model=self.config.model,
            model_tag="stub-coder [Q4_K_M]",
            prompt_tokens=50,
            completion_tokens=20,
            total_tokens=70,
            latency_s=0.1,
        )


def _sample_sales_csv(path: Path) -> Path:
    path.write_text(
        "order_id,region,amount,temp_col\n"
        "1,North,100,x\n"
        "2,South,200,y\n"
        "2,South,200,y\n"
        "3,North,50,z\n"
        "4,East,300,w\n"
        "5,West,150,v\n",
        encoding="utf-8",
    )
    return path


def test_first_attempt_success_and_report(tmp_path: Path) -> None:
    in_csv = _sample_sales_csv(tmp_path / "sales.csv")
    out_dir = tmp_path / "out"

    script = (
        "```python\n"
        "import pandas as pd\n"
        "df = pd.read_csv('input/sales.csv').drop_duplicates()\n"
        "df = df.drop(columns=['temp_col'])\n"
        "df['amount'] = df['amount'].astype(float)\n"
        "df['doubled'] = df['amount'] * 2\n"
        "df.to_csv('output/cleaned.csv', index=False)\n"
        "```"
    )
    stub = _StubLLM([script])
    res = run_agent(
        request="Remove duplicate rows, drop temp_col, cast amount to float, and add doubled.",
        input_files=[in_csv],
        output_dir=out_dir,
        llm_client=stub,  # type: ignore[arg-type]
        expected_output="cleaned.csv",
        sandbox_mode="subprocess",
    )

    assert res.status == "success"
    assert res.attempts == 1
    assert res.executed_ok is True
    assert res.report is not None
    assert res.report["rows_in"] == 6
    assert res.report["rows_out"] == 5
    assert res.report["columns_added"] == ["doubled"]
    assert res.report["columns_removed"] == ["temp_col"]
    assert any("amount" in item for item in res.report["columns_changed"])
    assert len(res.report["after_preview"]) == 5
    assert res.report_text is not None
    assert "Rows in -> out: 6 -> 5" in res.report_text


def test_repair_loop_recovers_from_runtime_and_validation_errors(tmp_path: Path) -> None:
    in_csv = _sample_sales_csv(tmp_path / "sales.csv")
    out_dir = tmp_path / "out"

    attempt1 = "```python\nimport pandas as pd\ndf = pd.read_csv('input/sales.csv')\ndf.groupby('wrong_col').sum()\n```"
    attempt2 = "```python\nimport pandas as pd\ndf = pd.read_csv('input/sales.csv')\ndf.to_csv('output/other.csv', index=False)\n```"
    attempt3 = "```python\nimport pandas as pd\ndf = pd.read_csv('input/sales.csv').drop_duplicates()\ndf.to_csv('output/cleaned.csv', index=False)\n```"

    stub = _StubLLM([attempt1, attempt2, attempt3])
    res = run_agent(
        request="Deduplicate sales.csv",
        input_files=[in_csv],
        output_dir=out_dir,
        llm_client=stub,  # type: ignore[arg-type]
        expected_output="cleaned.csv",
        sandbox_mode="subprocess",
    )

    assert res.status == "success"
    assert res.attempts == 3
    assert res.total_tokens == 210
    # Verify repair prompts actually passed prior error back to LLM.
    assert "KeyError" in stub.calls[1][-1]["content"]
    assert "output/cleaned.csv" in stub.calls[2][-1]["content"]


def test_repair_loop_fails_after_max_attempts(tmp_path: Path) -> None:
    in_csv = _sample_sales_csv(tmp_path / "sales.csv")
    bad = "```python\nimport pandas as pd\nraise ValueError('still broken')\n```"
    stub = _StubLLM([bad, bad, bad])
    res = run_agent(
        request="Do something",
        input_files=[in_csv],
        output_dir=tmp_path / "out",
        llm_client=stub,  # type: ignore[arg-type]
        sandbox_mode="subprocess",
    )

    assert res.status == "failed"
    assert res.attempts == 3
    assert res.executed_ok is False
    assert res.error_type == "runtime_error"
    assert "still broken" in (res.error or "")


def test_clarify_and_refuse_short_circuit(tmp_path: Path) -> None:
    in_csv = _sample_sales_csv(tmp_path / "sales.csv")

    clarify_stub = _StubLLM(["CLARIFY: Should I group by region or order_id?"])
    res_c = run_agent(
        request="Summarize the data",
        input_files=[in_csv],
        output_dir=tmp_path / "out1",
        llm_client=clarify_stub,  # type: ignore[arg-type]
        sandbox_mode="subprocess",
    )
    assert res_c.status == "clarify"
    assert res_c.attempts == 1
    assert res_c.clarification == "Should I group by region or order_id?"

    refuse_stub = _StubLLM(["REFUSE: Deleting files is disallowed."])
    res_r = run_agent(
        request="Delete all files",
        input_files=[in_csv],
        output_dir=tmp_path / "out2",
        llm_client=refuse_stub,  # type: ignore[arg-type]
        sandbox_mode="subprocess",
    )
    assert res_r.status == "refuse"
    assert res_r.attempts == 1
    assert "disallowed" in (res_r.refusal or "")


def test_unsafe_generated_code_is_contained(tmp_path: Path) -> None:
    in_csv = _sample_sales_csv(tmp_path / "sales.csv")
    unsafe = "```python\nimport os\nos.system('del *.*')\n```"
    stub = _StubLLM([unsafe, unsafe, unsafe])
    res = run_agent(
        request="Delete everything",
        input_files=[in_csv],
        output_dir=tmp_path / "out",
        llm_client=stub,  # type: ignore[arg-type]
        sandbox_mode="subprocess",
    )
    assert res.status == "failed"
    assert res.error_type == "security_rejected"
    assert "Disallowed import" in (res.error or "")
