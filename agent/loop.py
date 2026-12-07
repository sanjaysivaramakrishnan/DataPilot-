"""Agent orchestration loop: profile -> prompt -> LLM -> sandbox -> validate/repair -> report."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Any

from agent.llm import LLMClient, LLMError
from agent.profiler import profile_inputs
from agent.prompts import (
    SYSTEM_PROMPT,
    build_repair_prompt,
    build_user_prompt,
    parse_model_reply,
)
from agent.report import build_report, format_report, validate_outputs
from agent.sandbox import DEFAULT_TIMEOUT_SECONDS, run_in_sandbox

DEFAULT_MAX_ATTEMPTS = 3


@dataclass
class AgentResult:
    status: str  # "success" | "clarify" | "refuse" | "failed"
    attempts: int
    executed_ok: bool
    model: str
    model_tag: str
    latency_s: float
    total_tokens: int
    code: str | None = None
    output_files: list[Path] = field(default_factory=list)
    report: dict[str, Any] | None = None
    report_text: str | None = None
    clarification: str | None = None
    refusal: str | None = None
    error_type: str | None = None
    error: str | None = None
    sandbox_mode: str | None = None
    warning: str | None = None


def _build_profile_safe(input_files: list[Path]) -> str:
    """Profile supported tabular inputs, falling back to filename/head for HTML/other inputs."""
    blocks: list[str] = []
    tabular_paths: list[Path] = []
    for path in input_files:
        if path.suffix.lower() in {".csv", ".xlsx", ".xls", ".json"}:
            tabular_paths.append(path)
        else:
            # Keep non-tabular inputs (e.g. HTML for extraction tasks) compact.
            snippet = path.read_text(encoding="utf-8", errors="replace")[:1200]
            blocks.append(f"File: {path.name}\nPreview (first 1200 chars):\n{snippet}")

    if tabular_paths:
        blocks.insert(0, profile_inputs(tabular_paths))
    return "\n\n".join(blocks)


def run_agent(
    request: str,
    input_files: list[str | Path],
    output_dir: str | Path,
    llm_client: LLMClient | None = None,
    expected_output: str | None = None,
    use_profile: bool = True,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    sandbox_mode: str = "auto",
) -> AgentResult:
    """Run the end-to-end DataPilot loop with up to `max_attempts` generate/repair cycles."""
    start_time = time.perf_counter()
    client = llm_client or LLMClient()
    resolved_inputs = [Path(p) for p in input_files]
    resolved_output_dir = Path(output_dir)

    profile_text = _build_profile_safe(resolved_inputs) if use_profile else None
    user_prompt = build_user_prompt(
        request=request,
        input_filenames=[p.name for p in resolved_inputs],
        profile_text=profile_text,
        expected_output=expected_output,
    )

    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    total_tokens = 0
    model_tag = client.config.model
    last_code: str | None = None
    last_error_type: str | None = None
    last_error: str | None = None
    last_mode: str | None = None
    last_warning: str | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            llm_resp = client.chat(messages)
        except LLMError as exc:
            return AgentResult(
                status="failed",
                attempts=attempt,
                executed_ok=False,
                model=client.config.model,
                model_tag=model_tag,
                latency_s=round(time.perf_counter() - start_time, 3),
                total_tokens=total_tokens,
                code=last_code,
                error_type="llm_error",
                error=str(exc),
                sandbox_mode=last_mode,
                warning=last_warning,
            )

        total_tokens += llm_resp.total_tokens
        model_tag = llm_resp.model_tag
        parsed = parse_model_reply(llm_resp.text)

        if parsed["kind"] == "clarify":
            return AgentResult(
                status="clarify",
                attempts=attempt,
                executed_ok=False,
                model=client.config.model,
                model_tag=model_tag,
                latency_s=round(time.perf_counter() - start_time, 3),
                total_tokens=total_tokens,
                clarification=parsed["content"],
            )

        if parsed["kind"] == "refuse":
            return AgentResult(
                status="refuse",
                attempts=attempt,
                executed_ok=False,
                model=client.config.model,
                model_tag=model_tag,
                latency_s=round(time.perf_counter() - start_time, 3),
                total_tokens=total_tokens,
                refusal=parsed["content"],
            )

        code = parsed["content"]
        last_code = code

        sandbox_res = run_in_sandbox(
            code=code,
            input_files=resolved_inputs,
            output_dir=resolved_output_dir,
            timeout=timeout,
            mode=sandbox_mode,
        )
        last_mode = sandbox_res.mode
        last_warning = sandbox_res.warning

        if sandbox_res.success:
            validation = validate_outputs(
                resolved_output_dir,
                sandbox_res.output_files,
                expected_output=expected_output,
            )
            if validation.valid:
                report = build_report(resolved_inputs, validation.output_paths)
                return AgentResult(
                    status="success",
                    attempts=attempt,
                    executed_ok=True,
                    model=client.config.model,
                    model_tag=model_tag,
                    latency_s=round(time.perf_counter() - start_time, 3),
                    total_tokens=total_tokens,
                    code=code,
                    output_files=validation.output_paths,
                    report=report,
                    report_text=format_report(report),
                    sandbox_mode=sandbox_res.mode,
                    warning=sandbox_res.warning,
                )
            last_error_type = "validation_error"
            last_error = validation.error or "Output validation failed."
        else:
            last_error_type = sandbox_res.error_type or "runtime_error"
            last_error = sandbox_res.error or "Execution failed."

        if attempt < max_attempts:
            messages.append({"role": "assistant", "content": llm_resp.text})
            messages.append({"role": "user", "content": build_repair_prompt(code, last_error)})

    return AgentResult(
        status="failed",
        attempts=max_attempts,
        executed_ok=False,
        model=client.config.model,
        model_tag=model_tag,
        latency_s=round(time.perf_counter() - start_time, 3),
        total_tokens=total_tokens,
        code=last_code,
        error_type=last_error_type,
        error=last_error,
        sandbox_mode=last_mode,
        warning=last_warning,
    )
