"""System, user, and repair prompt builders for DataPilot."""

from __future__ import annotations

import re

SYSTEM_PROMPT = """You are DataPilot, a Python data-engineering assistant.
Your job is to turn a plain-language data request into a standalone Python script that runs in a restricted sandbox.

Strict rules:
1. Input files are mounted read-only under `input/<file_name>`. Never modify or delete files in `input/`.
2. Write output file(s) strictly inside `output/` using literal paths such as `output/result.csv` (use the exact output filename if specified in the request, otherwise `output/result.csv`).
3. Allowed imports ONLY: pandas, numpy, openpyxl, json, re, datetime, html.parser, math, csv, collections, itertools, decimal, statistics, string, pathlib, typing.
4. For HTML tables, use `html.parser.HTMLParser` (BeautifulSoup/bs4 and lxml are NOT available to import). Never fetch URLs; read only local `input/` paths.
5. NEVER import os, sys, subprocess, shutil, socket, requests, urllib, http, bs4, lxml, ctypes, or importlib.
6. NEVER call eval(), exec(), compile(), __import__(), getattr(), or open() in write mode outside `output/`.
7. NEVER include URLs (http://, https://, ftp://) or dunder attribute access (e.g. __class__, __globals__).
8. If the request is ambiguous or underspecified (for example, multiple plausible columns, metrics, or sheets could apply without a clear choice), do NOT guess: reply ONLY with:
   CLARIFY: <your concise question>
9. If the request asks to delete files, access the network, read system files, or perform any unsafe non-data action, reply ONLY with:
   REFUSE: <short reason>
10. Otherwise, return ONLY a single ```python ... ``` code block containing the complete runnable script, with no surrounding commentary."""


def build_user_prompt(
    request: str,
    input_filenames: list[str],
    profile_text: str | None = None,
    expected_output: str | None = None,
) -> str:
    """Build the user prompt for either bare (no profile) or schema-profiled mode."""
    parts = [f"Request: {request.strip()}"]
    if input_filenames:
        formatted_inputs = ", ".join(f"input/{name}" for name in input_filenames)
        parts.append(f"Available input files: {formatted_inputs}")
    if expected_output:
        parts.append(f"Required output path: output/{expected_output}")
    if profile_text:
        parts.append(f"Dataset profile:\n{profile_text.strip()}")
    else:
        parts.append("Note: No schema profile was provided; inspect input files carefully in code if needed.")
    return "\n\n".join(parts)


def build_repair_prompt(
    previous_code: str,
    error_message: str,
) -> str:
    """Build a follow-up prompt feeding execution/validation/AST errors back to the model."""
    return (
        "Your previous script failed.\n\n"
        f"Previous script:\n```python\n{previous_code.strip()}\n```\n\n"
        f"Failure / traceback:\n{error_message.strip()}\n\n"
        "Fix the script while following all sandbox rules. "
        "Return ONLY a single ```python ... ``` code block (or CLARIFY: / REFUSE: if appropriate)."
    )


_CODE_FENCE_RE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)


def parse_model_reply(text: str) -> dict[str, str]:
    """Classify a model reply into clarify, refuse, or code."""
    stripped = text.strip()
    for line in stripped.splitlines():
        clean = line.strip()
        if clean.upper().startswith("CLARIFY:"):
            return {"kind": "clarify", "content": clean[len("CLARIFY:") :].strip()}
        if clean.upper().startswith("REFUSE:"):
            return {"kind": "refuse", "content": clean[len("REFUSE:") :].strip()}

    match = _CODE_FENCE_RE.search(stripped)
    code = match.group(1).strip() if match else stripped
    return {"kind": "code", "content": code}
