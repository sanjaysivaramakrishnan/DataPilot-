"""Guardrail tests for the AST allowlist and sandbox runner."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agent.sandbox import (
    FALLBACK_WARNING,
    MAX_CAPTURE_BYTES,
    _run_subprocess_fallback,
    check_code_safety,
    check_docker_available,
    run_in_sandbox,
)


class TestAstAllowlist:
    def test_allows_safe_pandas_and_output_write(self) -> None:
        code = (
            "import pandas as pd\n"
            "from html.parser import HTMLParser\n"
            "from pathlib import Path\n"
            "df = pd.read_csv('input/sales.csv')\n"
            "df = df.rename(columns={'amount': 'total'})\n"
            "df['label'] = df['label'].astype(str).str.replace('$', '', regex=False)\n"
            "df.to_csv('output/clean.csv', index=False)\n"
            "with open(Path('output') / 'meta.txt', 'w') as f:\n"
            "    f.write('ok')\n"
        )
        res = check_code_safety(code)
        assert res["allowed"] is True
        assert res["reasons"] == []

    @pytest.mark.parametrize(
        "stmt",
        [
            "import os",
            "import sys",
            "import subprocess",
            "import socket",
            "import shutil",
            "import requests",
            "import urllib.request",
            "from http.client import HTTPConnection",
            "import ctypes",
            "import importlib",
            "from . import helper",
        ],
    )
    def test_rejects_disallowed_imports(self, stmt: str) -> None:
        res = check_code_safety(stmt)
        assert res["allowed"] is False
        assert res["reasons"]

    @pytest.mark.parametrize(
        "code",
        [
            "eval('1+1')",
            "exec('x=1')",
            "compile('1', '', 'eval')",
            "__import__('os')",
            "getattr(object, '__subclasses__')",
            "os.system('dir')",
            "shutil.rmtree('output')",
        ],
    )
    def test_rejects_dangerous_calls(self, code: str) -> None:
        res = check_code_safety(code)
        assert res["allowed"] is False
        assert res["reasons"]

    @pytest.mark.parametrize(
        "code",
        [
            "open('evil.txt', 'w')",
            "open('../escape.txt', 'w')",
            "open('output/../escape.txt', 'w')",
            "open('/tmp/abs.txt', 'a')",
            "open('C:/temp/abs.txt', 'w')",
            "p = 'output/x.txt'\nopen(p, 'w')",
            "m = 'w'\nopen('output/x.txt', m)",
            "from pathlib import Path\nPath('outside.txt').write_text('x')",
            "from pathlib import Path\nPath('input/data.csv').unlink()",
            "from pathlib import Path\nPath('output/a.csv').rename('b.csv')",
            "import pandas as pd\npd.DataFrame().to_csv('../escape.csv')",
        ],
    )
    def test_rejects_writes_outside_output_and_mutations(self, code: str) -> None:
        res = check_code_safety(code)
        assert res["allowed"] is False
        assert res["reasons"]

    def test_allows_readonly_open_on_input(self) -> None:
        code = "with open('input/data.csv', 'r') as f:\n    data = f.read()\n"
        res = check_code_safety(code)
        assert res["allowed"] is True

    @pytest.mark.parametrize(
        "code",
        [
            "import pandas as pd\npd.read_csv('https://evil.example.com/a.csv')",
            "url = 'http://127.0.0.1:8080/secret'",
            "url = 'ftp://example.com/file'",
            "host = 'evil.com'\nurl = f'https://{host}/data'",
        ],
    )
    def test_rejects_url_literals(self, code: str) -> None:
        res = check_code_safety(code)
        assert res["allowed"] is False
        assert any("URL" in r for r in res["reasons"])

    @pytest.mark.parametrize(
        "code",
        [
            "x = ().__class__.__bases__[0].__subclasses__()",
            "x = __builtins__",
        ],
    )
    def test_rejects_dunder_escapes(self, code: str) -> None:
        res = check_code_safety(code)
        assert res["allowed"] is False
        assert res["reasons"]

    def test_reports_syntax_error_cleanly(self) -> None:
        res = check_code_safety("def broken(:")
        assert res["allowed"] is False
        assert "SyntaxError" in res["reasons"][0]


class TestSandboxExecution:
    def test_safe_script_runs_in_subprocess_fallback(self, tmp_path: Path) -> None:
        in_csv = tmp_path / "sales.csv"
        in_csv.write_text("region,amount\nNorth,10\nSouth,20\nNorth,5\n", encoding="utf-8")
        out_dir = tmp_path / "out"

        code = (
            "import pandas as pd\n"
            "df = pd.read_csv('input/sales.csv')\n"
            "res = df.groupby('region', as_index=False)['amount'].sum()\n"
            "res.to_csv('output/totals.csv', index=False)\n"
            "print('rows:', len(res))\n"
        )
        result = run_in_sandbox(code, [in_csv], output_dir=out_dir, mode="subprocess")
        assert result.success is True
        assert result.mode == "subprocess"
        assert result.warning is not None and FALLBACK_WARNING in result.warning
        assert result.output_files == ["output/totals.csv"]
        assert (out_dir / "totals.csv").exists()
        assert "rows: 2" in result.stdout

    def test_minimal_env_drops_parent_secrets(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FAKE_API_KEY", "super-secret-value")
        # Bypass AST directly via _run_subprocess_fallback to inspect child os.environ.
        code = "import os\nprint('HAS_SECRET:', 'FAKE_API_KEY' in os.environ)\nprint('KEYS:', sorted(os.environ.keys()))\n"
        result = _run_subprocess_fallback(code, [], None, timeout=10, warning_reason="test")
        assert result.success is True
        assert "HAS_SECRET: False" in result.stdout

    def test_readonly_input_cannot_be_modified(self, tmp_path: Path) -> None:
        in_csv = tmp_path / "data.csv"
        in_csv.write_text("a\n1\n", encoding="utf-8")
        code = "with open('input/data.csv', 'w') as f:\n    f.write('tampered')\n"
        # First check AST blocks it:
        ast_res = run_in_sandbox(code, [in_csv], mode="subprocess")
        assert ast_res.success is False
        assert ast_res.error_type == "security_rejected"

        # Also verify OS read-only + hash check in fallback runner directly:
        fb_res = _run_subprocess_fallback(code, [in_csv], None, timeout=10, warning_reason="test")
        assert fb_res.success is False
        assert fb_res.error_type in {"runtime_error", "input_modified"}

    def test_timeout_kills_infinite_loop(self) -> None:
        code = "while True:\n    pass\n"
        result = run_in_sandbox(code, [], timeout=2, mode="subprocess")
        assert result.success is False
        assert result.error_type == "timeout"

    def test_stdout_is_capped(self) -> None:
        code = "for _ in range(10000):\n    print('X' * 100)\n"
        result = run_in_sandbox(code, [], timeout=10, mode="subprocess")
        assert result.success is True
        assert len(result.stdout.encode("utf-8")) <= MAX_CAPTURE_BYTES

    def test_docker_check_returns_clean_tuple(self) -> None:
        available, detail = check_docker_available()
        assert isinstance(available, bool)
        assert isinstance(detail, str) and len(detail) > 0
