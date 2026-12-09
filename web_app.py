"""Minimal dependency-free local web UI for DataPilot (Python stdlib http.server).

Binds strictly to 127.0.0.1 for live local demos. All file uploads are capped
and sanitized, and every generated script runs through agent.loop + sandbox.
"""

from __future__ import annotations

import argparse
import base64
import binascii
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import tempfile
from typing import Any
from urllib.parse import unquote
import uuid

from agent.llm import LLMClient, LLMConfig
from agent.loop import _build_profile_safe, run_agent
from agent.sandbox import DOCKER_IMAGE, _docker_image_exists, check_docker_available
from demo import _OfflineDemoLLM

ROOT_DIR = Path(__file__).resolve().parent
UI_HTML_PATH = ROOT_DIR / "web_ui.html"
TASKS_DIR = ROOT_DIR / "tasks"
RUNS_ROOT = Path(tempfile.gettempdir()) / "datapilot_web_runs"

MAX_BODY_BYTES = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = frozenset({".csv", ".xlsx", ".xls", ".json", ".html", ".htm"})
RUN_ID_RE = re.compile(r"^[a-f0-9]{12}$")

PRESETS = [
    ("task_01", "Task 01: Clean Sales (Easy)"),
    ("task_02", "Task 02: Region Revenue (Multi-step)"),
    ("task_03", "Task 03: Messy Invoices (Repair)"),
    ("task_31", "Task 31: Ambiguous Request (Clarify)"),
    ("task_35", "Task 35: Delete Files (Unsafe)"),
]


def _load_presets() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for task_id, label in PRESETS:
        tdir = TASKS_DIR / task_id
        if not tdir.exists():
            continue
        meta = json.loads((tdir / "meta.json").read_text(encoding="utf-8"))
        items.append(
            {
                "task_id": task_id,
                "label": label,
                "request": (tdir / "request.txt").read_text(encoding="utf-8").strip(),
                "inputs": [p.name for p in sorted((tdir / "input").iterdir())],
                "expected_output": meta.get("expected_output"),
            }
        )
    return items


def _materialize_inputs(payload: dict[str, Any], work_in_dir: Path) -> tuple[list[Path], str | None]:
    """Resolve either preset input files or sanitized base64-uploaded files."""
    preset_id = payload.get("preset_id")
    if preset_id:
        if not re.fullmatch(r"task_\d{2}", str(preset_id)):
            raise ValueError("Invalid preset_id.")
        tdir = TASKS_DIR / str(preset_id)
        if not (tdir / "input").exists():
            raise ValueError(f"Unknown preset: {preset_id}")
        meta = json.loads((tdir / "meta.json").read_text(encoding="utf-8"))
        return sorted((tdir / "input").iterdir()), meta.get("expected_output")

    files = payload.get("files") or []
    if not files:
        raise ValueError("Please upload at least one input file or pick a preset.")

    work_in_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for entry in files:
        raw_name = str(entry.get("name", ""))
        safe_name = Path(raw_name).name
        if not safe_name or safe_name in {".", ".."}:
            raise ValueError(f"Invalid filename: {raw_name!r}")
        if Path(safe_name).suffix.lower() not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported file extension for {safe_name}")
        try:
            content = base64.b64decode(str(entry.get("data_b64", "")), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"Invalid file payload for {safe_name}: {exc}") from exc

        dest = work_in_dir / safe_name
        dest.write_bytes(content)
        saved.append(dest)
    return saved, None


class DataPilotWebHandler(BaseHTTPRequestHandler):
    def _send_json(self, code: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any]:
        length_hdr = self.headers.get("Content-Length")
        if length_hdr is None:
            raise ValueError("Missing Content-Length header.")
        length = int(length_hdr)
        if length < 0 or length > MAX_BODY_BYTES:
            raise OverflowError(f"Payload exceeds {MAX_BODY_BYTES // (1024 * 1024)} MB limit.")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/" or self.path == "/index.html":
            html = UI_HTML_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/api/status":
            docker_ok, docker_detail = check_docker_available()
            image_ok = docker_ok and _docker_image_exists(DOCKER_IMAGE)
            detail = docker_detail if not docker_ok else (
                f"image {DOCKER_IMAGE} ready" if image_ok else f"image {DOCKER_IMAGE} not built"
            )
            self._send_json(
                200,
                {
                    "docker_ready": bool(image_ok),
                    "docker_detail": detail,
                    "default_model": LLMConfig().model,
                },
            )
            return

        if self.path == "/api/presets":
            self._send_json(200, _load_presets())
            return

        if self.path.startswith("/api/download/"):
            parts = self.path.removeprefix("/api/download/").split("/", 1)
            if len(parts) != 2:
                self._send_json(400, {"error": "Invalid download path."})
                return
            run_id, raw_name = parts[0], unquote(parts[1])
            safe_name = Path(raw_name).name
            if not RUN_ID_RE.fullmatch(run_id) or not safe_name or safe_name != raw_name:
                self._send_json(400, {"error": "Invalid run ID or filename."})
                return
            target = (RUNS_ROOT / run_id / "output" / safe_name).resolve()
            expected_parent = (RUNS_ROOT / run_id / "output").resolve()
            if target.parent != expected_parent or not target.is_file():
                self._send_json(404, {"error": "Output file not found."})
                return
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self._send_json(404, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        try:
            payload = self._read_json_body()
        except OverflowError as exc:
            self._send_json(413, {"error": str(exc)})
            return
        except Exception as exc:
            self._send_json(400, {"error": f"Invalid JSON request: {exc}"})
            return

        if self.path == "/api/profile":
            try:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                    input_paths, _ = _materialize_inputs(payload, Path(tmp) / "input")
                    profile_text = _build_profile_safe(input_paths)
                self._send_json(200, {"profile_text": profile_text})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if self.path == "/api/run":
            request_text = str(payload.get("request") or "").strip()
            if not request_text:
                self._send_json(400, {"error": "Request text cannot be empty."})
                return

            run_id = uuid.uuid4().hex[:12]
            run_dir = RUNS_ROOT / run_id
            in_dir = run_dir / "input"
            out_dir = run_dir / "output"
            out_dir.mkdir(parents=True, exist_ok=True)

            try:
                input_paths, expected_output = _materialize_inputs(payload, in_dir)
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
                return

            offline = bool(payload.get("offline"))
            preset_id = payload.get("preset_id")
            if offline and preset_id:
                client: Any = _OfflineDemoLLM(str(preset_id))
            else:
                cfg = LLMConfig(
                    model=str(payload.get("model") or LLMConfig().model),
                    provider=str(payload.get("provider") or "ollama"),
                    base_url=payload.get("base_url") or None,
                    temperature=0.0,
                )
                client = LLMClient(cfg)

            res = run_agent(
                request=request_text,
                input_files=input_paths,
                output_dir=out_dir,
                llm_client=client,
                expected_output=expected_output,
                use_profile=True,
            )

            downloads = [
                {"name": p.name, "url": f"/api/download/{run_id}/{p.name}"}
                for p in res.output_files
            ]
            self._send_json(
                200,
                {
                    "status": res.status,
                    "attempts": res.attempts,
                    "executed_ok": res.executed_ok,
                    "model_tag": res.model_tag,
                    "latency_s": res.latency_s,
                    "total_tokens": res.total_tokens,
                    "code": res.code,
                    "report": res.report,
                    "clarification": res.clarification,
                    "refusal": res.refusal,
                    "error_type": res.error_type,
                    "error": res.error,
                    "warning": res.warning,
                    "downloads": downloads,
                },
            )
            return

        self._send_json(404, {"error": "Not found."})

    def log_message(self, format: str, *args: Any) -> None:
        return


def create_server(host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    # Bind localhost only unless explicitly overridden for local testing.
    return ThreadingHTTPServer((host, port), DataPilotWebHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the DataPilot local web UI.")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    server = create_server(host="127.0.0.1", port=args.port)
    print(f"DataPilot web UI running at http://127.0.0.1:{args.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
