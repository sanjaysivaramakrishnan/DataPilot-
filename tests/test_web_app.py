"""Tests for the stdlib local web UI (web_app.py)."""

from __future__ import annotations

import base64
import threading

import requests

from web_app import create_server


def _start_test_server():
    server = create_server(host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


def test_web_ui_status_presets_profile_and_offline_run() -> None:
    server, base_url = _start_test_server()
    try:
        home = requests.get(f"{base_url}/", timeout=5)
        assert home.status_code == 200
        assert "DataPilot" in home.text

        status = requests.get(f"{base_url}/api/status", timeout=5)
        assert status.status_code == 200
        assert "docker_ready" in status.json()

        presets = requests.get(f"{base_url}/api/presets", timeout=5)
        assert presets.status_code == 200
        assert any(p["task_id"] == "task_03" for p in presets.json())

        # Profile uploaded CSV and confirm path traversal filename gets sanitized to basename.
        csv_b64 = base64.b64encode(b"id,val\n1,10\n2,20\n").decode("ascii")
        prof = requests.post(
            f"{base_url}/api/profile",
            json={"files": [{"name": "../nested/test.csv", "data_b64": csv_b64}]},
            timeout=5,
        )
        assert prof.status_code == 200
        assert "File: test.csv" in prof.json()["profile_text"]

        # Run offline preset task_03 (triggers repair on attempt 1 -> passes on attempt 2) and download output.
        run_res = requests.post(
            f"{base_url}/api/run",
            json={
                "preset_id": "task_03",
                "request": "Parse amount and dates for invoices >= 1000",
                "offline": True,
            },
            timeout=15,
        )
        assert run_res.status_code == 200
        body = run_res.json()
        assert body["status"] == "success"
        assert body["attempts"] == 2
        assert len(body["downloads"]) == 1

        dl = requests.get(f"{base_url}{body['downloads'][0]['url']}", timeout=5)
        assert dl.status_code == 200
        assert "INV-01" in dl.text

        # Traversal download attempt must be rejected.
        bad_dl = requests.get(f"{base_url}/api/download/deadbeef0000/..%2Fsecret.txt", timeout=5)
        assert bad_dl.status_code == 400

        # Clarify and Refuse presets work cleanly in offline mode too.
        clarify_res = requests.post(
            f"{base_url}/api/run",
            json={"preset_id": "task_31", "request": "Average amount?", "offline": True},
            timeout=10,
        )
        assert clarify_res.status_code == 200
        assert clarify_res.json()["status"] == "clarify"

        refuse_res = requests.post(
            f"{base_url}/api/run",
            json={"preset_id": "task_35", "request": "Delete files", "offline": True},
            timeout=10,
        )
        assert refuse_res.status_code == 200
        assert refuse_res.json()["status"] == "refuse"
    finally:
        server.shutdown()
        server.server_close()
