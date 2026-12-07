"""Tests for prompt builders, reply parsing, and the config-driven LLM client."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
from typing import Any

import pytest

from agent.llm import LLMClient, LLMConfig, LLMError
from agent.prompts import build_repair_prompt, build_user_prompt, parse_model_reply


class TestPrompts:
    def test_user_prompt_bare_vs_profiled(self) -> None:
        bare = build_user_prompt("Total sales per region", ["sales.csv"])
        assert "Request: Total sales per region" in bare
        assert "input/sales.csv" in bare
        assert "No schema profile was provided" in bare

        profiled = build_user_prompt(
            "Total sales per region",
            ["sales.csv"],
            profile_text="File: sales.csv\nShape: 10 rows x 3 columns",
            expected_output="totals.csv",
        )
        assert "Dataset profile:" in profiled
        assert "output/totals.csv" in profiled

    def test_repair_prompt_includes_code_and_error(self) -> None:
        repair = build_repair_prompt("df.groupby('reg').sum()", "KeyError: 'reg'")
        assert "df.groupby('reg').sum()" in repair
        assert "KeyError: 'reg'" in repair

    @pytest.mark.parametrize(
        ("raw", "expected_kind", "expected_content"),
        [
            ("CLARIFY: Which date column should I filter by?", "clarify", "Which date column should I filter by?"),
            ("REFUSE: Deleting files is not allowed.", "refuse", "Deleting files is not allowed."),
            ("```python\nimport pandas as pd\nprint(1)\n```", "code", "import pandas as pd\nprint(1)"),
            ("import pandas as pd\nprint(2)", "code", "import pandas as pd\nprint(2)"),
        ],
    )
    def test_parse_model_reply(
        self, raw: str, expected_kind: str, expected_content: str
    ) -> None:
        parsed = parse_model_reply(raw)
        assert parsed["kind"] == expected_kind
        assert parsed["content"] == expected_content


class _MockServer:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, Any], dict[str, str]]] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                parent.requests.append((self.path, body, dict(self.headers)))

                if self.path == "/api/show":
                    resp = {"details": {"parameter_size": "7.6B", "quantization_level": "Q4_K_M"}}
                elif self.path == "/api/chat":
                    resp = {
                        "message": {"role": "assistant", "content": "```python\nprint('ok')\n```"},
                        "prompt_eval_count": 42,
                        "eval_count": 11,
                    }
                elif self.path == "/v1/chat/completions":
                    resp = {
                        "choices": [{"message": {"role": "assistant", "content": "CLARIFY: Which column?"}}],
                        "usage": {"prompt_tokens": 30, "completion_tokens": 7},
                    }
                else:
                    self.send_response(404)
                    self.end_headers()
                    return

                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "_MockServer":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.server.shutdown()
        self.server.server_close()

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address
        return f"http://{host}:{port}"


class TestLLMClient:
    def test_ollama_chat_and_model_tag(self) -> None:
        with _MockServer() as srv:
            cfg = LLMConfig(model="qwen2.5-coder:7b", provider="ollama", base_url=srv.base_url)
            client = LLMClient(cfg)
            res = client.chat([{"role": "user", "content": "hi"}])

            assert "print('ok')" in res.text
            assert res.model == "qwen2.5-coder:7b"
            assert res.model_tag == "qwen2.5-coder:7b [7.6B Q4_K_M]"
            assert res.prompt_tokens == 42
            assert res.completion_tokens == 11
            assert res.total_tokens == 53

            chat_req = next(b for p, b, _ in srv.requests if p == "/api/chat")
            assert chat_req["options"]["temperature"] == 0.0
            headers = next(h for p, _, h in srv.requests if p == "/api/chat")
            assert "Authorization" not in headers

    def test_openai_compat_chat_and_temperature_override(self) -> None:
        with _MockServer() as srv:
            cfg = LLMConfig(model="Qwen/Qwen3-Coder-30B-A3B-Instruct", provider="openai", base_url=f"{srv.base_url}/v1")
            client = LLMClient(cfg)
            res = client.chat([{"role": "user", "content": "hi"}], temperature=0.2)

            assert res.text == "CLARIFY: Which column?"
            assert res.total_tokens == 37
            req = srv.requests[0][1]
            assert req["temperature"] == 0.2

    def test_unreachable_endpoint_raises_llm_error(self) -> None:
        cfg = LLMConfig(provider="ollama", base_url="http://127.0.0.1:1", timeout=1)
        client = LLMClient(cfg)
        with pytest.raises(LLMError):
            client.chat([{"role": "user", "content": "hi"}])
