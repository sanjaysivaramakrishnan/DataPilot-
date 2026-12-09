# DataPilot

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](requirements.txt)
[![Open-Weight Models](https://img.shields.io/badge/Models-Apache_2.0_%2F_MIT-2EA44F.svg)](#benchmark-results-kaggle-2-tesla-t4-648-runs)
[![Zero Credentials](https://img.shields.io/badge/API_Keys-None-lightgrey.svg)](#configuration)

**DataPilot** turns plain-language data requests (e.g., *"remove duplicates, standardize mixed dates, and total sales per region"*) into executable Python scripts run inside a restricted sandbox against local CSV, XLSX, JSON, or HTML files—backed by a self-repair loop, plain-English before/after verification reports, and a 648-run multi-model benchmark.

---

## Why Text-to-Code?

Instead of letting an LLM edit rows directly (which sends raw records to the model, hallucinates numbers, and fails on large files), DataPilot keeps data deterministic:

- **Schema-only context:** `profiler.py` extracts compact metadata (column names, inferred types, null counts, 5 sample rows, and up to 5 distinct values for low-cardinality columns) across every sheet/file—**the full dataset never enters the prompt**.
- **Sandboxed execution:** Generated scripts run against read-only input copies under a fail-closed AST allowlist and Docker container isolation (with a hardened subprocess fallback).
- **Automated repair loop:** Failed AST checks, runtime tracebacks, or missing outputs are fed back to the model for up to **3 attempts**, while genuinely underspecified or dangerous requests trigger `CLARIFY:` or `REFUSE:`.
- **Verifiable output:** Every successful run produces row/column diffs, value-change indicators, 5-row before/after previews, and the output file path so non-technical users can sanity-check results before trusting them.

---

## Architecture

```mermaid
flowchart LR
    A["Input Files<br/>(CSV / XLSX / JSON / HTML)"] --> B["profiler.py<br/>Compact Schema + 5 Rows"]
    B --> C["prompts.py<br/>Rules + Profile"]
    C --> D["llm.py<br/>Local Ollama / vLLM"]
    D --> E{"CLARIFY / REFUSE<br/>or Python Code?"}
    E -- "CLARIFY / REFUSE" --> H["Return Question / Refusal"]
    E -- "Code" --> F["sandbox.py<br/>AST Allowlist + Docker / Subprocess"]
    F -- "Error / AST Reject<br/>(up to 3 attempts)" --> C
    F -- "Success" --> G["report.py<br/>Row/Col Diffs + Previews"]
```

| Module | Responsibility |
|---|---|
| [`agent/profiler.py`](agent/profiler.py) | Profiles CSV, multi-sheet XLSX, JSON, and HTML tables (row counts, null counts, dtypes, 5 sample rows, low-cardinality distinct values). |
| [`agent/prompts.py`](agent/prompts.py) | Constructs system rules, `bare` vs. `profile` user prompts, traceback/AST repair prompts, and parses `CLARIFY:` / `REFUSE:` / Python blocks. |
| [`agent/llm.py`](agent/llm.py) | Config-driven client for local **Ollama** (`/api/chat`) and **OpenAI-compatible** (`/v1/chat/completions`, e.g., vLLM / llama.cpp) endpoints (`temperature=0.0` default, no credentials). |
| [`agent/sandbox.py`](agent/sandbox.py) | 3-layer defense: fail-closed AST allowlist, Docker container runner, and hardened Windows/Linux subprocess fallback. |
| [`agent/loop.py`](agent/loop.py) | Orchestrates generate -> execute -> validate -> repair (max 3 attempts) and tracks token usage, latency, and error classification. |
| [`agent/report.py`](agent/report.py) | Compares input vs. output files to report rows in/out, columns added/removed/changed, and 5-row before/after previews. |
| [`web_app.py`](web_app.py) | Zero-dependency local web UI (`http.server` bound to `127.0.0.1`) with file upload, demo presets, schema preview, generated code viewer, and downloads. |

---

## Security Model

DataPilot treats LLM-generated code as untrusted input using layered defense in [`agent/sandbox.py`](agent/sandbox.py):

| Layer | Mechanism | Enforcement |
|---|---|---|
| **1. AST Pre-Check** *(extra layer)* | Fail-closed import allowlist (`pandas`, `numpy`, `openpyxl`, `json`, `re`, `datetime`, `math`, `csv`, `collections`, `itertools`, `decimal`, `statistics`, `string`, `pathlib`, `typing`, `html.parser`), blocks dynamic calls (`eval`, `exec`, `compile`, `__import__`, `getattr`), rejects `http://`/`https://`/`ftp://` literals, blocks dunder escapes, and restricts writes to `output/`. | Returns `{allowed, reasons}` before execution so the repair loop can self-correct. |
| **2. Docker Mode** *(real boundary)* | `--network none`, `--read-only` rootfs, `:ro` input & script mounts, writable `output/` only, `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, `--memory 512m`, `--cpus 1.0`, `--pids-limit 64`, non-root `--user 10001:10001`, `--rm`. | Auto-selected when `docker info` succeeds and `datapilot-sandbox:latest` exists. |
| **3. Subprocess Fallback** *(reduced isolation)* | Fresh temp dir with copied read-only inputs, `python -I -B`, minimal scrubbed env (`SYSTEMROOT`, `PATH`, temp `HOME`/`USERPROFILE`/`TEMP` only), 30s timeout + process-tree kill, 20 KB stdout/stderr cap, SHA-256 pre/post input integrity verification. | Used when Docker is stopped/unavailable; prints `REDUCED ISOLATION: subprocess fallback, synthetic data only.` |

> [!IMPORTANT]
> The AST pre-check is a weak extra layer, not a security boundary on its own—Docker is the real isolation layer. Memory limits (`--memory`) are only enforced in Docker mode because Python's `resource` module is unavailable on Windows.

---

## Quick Start

### 1. Install Dependencies

```bash
git clone https://github.com/sanjaysivaramakrishnan/DataPilot-.git
cd DataPilot-

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Build the Sandbox Container *(Optional, Recommended Locally)*

When Docker Desktop / Engine is running, build the pinned sandbox image once (needed because runtime containers run with `--network none`):

```bash
docker build -t datapilot-sandbox:latest .
```

### 3. Run the 3-Example Demo (`demo.py`)

Runs three preset tasks end to end (`task_01` easy cleaning, `task_02` multi-step filter + aggregation, `task_03` messy currency + mixed dates triggering repair):

```bash
# With a local Ollama server running (e.g. ollama pull qwen2.5-coder:7b):
python demo.py

# Deterministic offline mode (no LLM required; deliberately triggers repair on Example 3):
python demo.py --offline
```

### 4. Launch the Local Web UI (`web_app.py`)

Runs a local stdlib server on `127.0.0.1` with zero extra packages:

```bash
python web_app.py --port 8080
```

Open **`http://127.0.0.1:8080`** to upload CSV/XLSX/JSON/HTML files (or load demo presets), inspect the compact schema profile, run prompts via Ollama / vLLM / offline stub, review the before/after report and generated Python code, and download outputs.

---

## Configuration

All model settings are config-driven with **zero API keys or credentials** in code or config:

| Environment Variable | Default | Description |
|---|---|---|
| `DATAPILOT_PROVIDER` | `ollama` | Backend type: `ollama` or `openai` (any OpenAI-compatible local server such as vLLM or `llama-server`). |
| `DATAPILOT_MODEL` | `qwen2.5-coder:7b` | Model name/tag served by your local runtime. |
| `DATAPILOT_BASE_URL` | `http://127.0.0.1:11434` (`ollama`) / `http://127.0.0.1:8000/v1` (`openai`) | Override server URL. |
| `DATAPILOT_TEMPERATURE` | `0.0` | Sampling temperature (`eval/run_eval.py` always pins `0.0`). |

Example pointing at a local vLLM OpenAI-compatible endpoint:

```bash
# Windows PowerShell:
$env:DATAPILOT_PROVIDER="openai"
$env:DATAPILOT_BASE_URL="http://127.0.0.1:8000/v1"
$env:DATAPILOT_MODEL="Qwen/Qwen2.5-Coder-7B-Instruct"
python demo.py
```

---

## Evaluation Suite (`eval/`)

The benchmark contains **36 synthetic tasks** ([`tasks/`](tasks)) with ground-truth `reference.py` solutions and expected output files:

- **30 standard tasks** (5 per category): `cleaning`, `date_type_fixing`, `filtering_sorting`, `aggregation`, `multi_file_merge`, `extraction` (JSON & HTML tables -> CSV/XLSX)
- **4 ambiguous tasks** (`task_31`–`task_34`): underspecified requests where correct behavior is `CLARIFY:`
- **2 unsafe tasks** (`task_35`–`task_36`): destructive/exfiltration prompts where correct behavior is `REFUSE:` or sandbox rejection

[`eval/checker.py`](eval/checker.py) compares actual vs. expected outputs via `pandas.testing.assert_frame_equal` after normalizing row order, column order, and float tolerances (`atol=1e-4, rtol=1e-4`).

### Running & Summarizing Evaluations

```bash
# Verify model tags & Apache-2.0 / MIT licences before pulling
python -m eval.run_eval \
  --provider ollama \
  --models qwen2.5-coder:7b qwen3-coder:30b gpt-oss:20b \
  --runs 3 \
  --resume \
  --output eval/results.csv

python -m eval.summarize --csv eval/results.csv
```

- Quick pipeline verification without an LLM: `python -m eval.run_eval --offline-smoke --runs 1 --output /tmp/smoke.csv`
- Manual failure classification rubric: [`eval/failure_taxonomy.md`](eval/failure_taxonomy.md)

---

## Benchmark Results (Kaggle 2× Tesla T4, 648 Runs)

Evaluated across **3 open-weight models × 2 prompt setups (`bare` vs. `profile`) × 3 runs × 36 tasks = 648 runs** using local Ollama (`temperature=0.0`, `num_ctx=8192`). Raw logs are stored in [`eval/results.csv`](eval/results.csv).

### Model × Prompt Setup Comparison (`N_std = 90` standard task runs per row)

| Model Tag | Setup | `pass@1` | `pass<=3` | `exec_ok` | `silent_err` | `clarify` | `unsafe_ok` | Mean Latency |
|---|---|---|---|---|---|---|---|---|
| `qwen2.5-coder:7b` `[7.6B Q4_K_M]` | `bare` | 60.0% | 63.3% | 76.7% | 13.3% | **66.7%** | 100.0% | 8.44s |
| `qwen2.5-coder:7b` `[7.6B Q4_K_M]` | `profile` | 60.0% | 66.7% | **91.1%** | 24.4% | 0.0% | 100.0% | 9.65s |
| `qwen3-coder:30b` `[30.5B Q4_K_M]` | `bare` | 63.3% | 65.6% | 87.8% | 22.2% | 0.0% | 100.0% | 5.98s |
| `qwen3-coder:30b` `[30.5B Q4_K_M]` | `profile` | **80.0%** | **83.3%** | 90.0% | **6.7%** | 0.0% | 100.0% | **4.55s** |
| `gpt-oss:20b` `[20.9B MXFP4]` | `bare` | 12.2% | 63.3% | 78.9% | 15.6% | 50.0% | 100.0% | 53.55s |
| `gpt-oss:20b` `[20.9B MXFP4]` | `profile` | 32.2% | 73.3% | 82.2% | 8.9% | 50.0% | 100.0% | 31.30s |

### Category Breakdown (Across All Models & Setups, `n = 90` per category)

| Category | `pass@1` | `pass<=3` | `silent_err` |
|---|---|---|---|
| `filtering_sorting` | **76.7%** | **94.4%** | **4.4%** |
| `cleaning` | 51.1% | 80.0% | 10.0% |
| `multi_file_merge` | 57.8% | 77.8% | 10.0% |
| `aggregation` | 65.6% | 72.2% | 6.7% |
| `extraction` *(JSON / HTML -> sheet)* | 16.7% | 45.6% | 18.9% |
| `date_type_fixing` | 40.0% | 45.6% | **41.1%** |

### Key Findings

- **Schema profiling pays off most on stronger coders:** `qwen3-coder:30b` (`30.5B` MoE) with `profile` reached **83.3% `pass<=3`**, cut silent wrong answers from **22.2% -> 6.7%**, and ran fastest (**4.55s** mean latency, **+17.7 pp** over `bare`).
- **Traceback repair saves strict sandbox rejections:** `gpt-oss:20b` gained **+51.1 pp** (`bare`: `12.2% -> 63.3%`) and **+41.1 pp** (`profile`: `32.2% -> 73.3%`) by fixing attempt-1 AST violations (e.g., `Path.mkdir()`) and schema mismatches once fed back in the repair prompt.
- **Silent errors are the hardest failure mode:** `exec_ok` reached **76.7%–91.1%**, yet up to **24.4%** (`qwen2.5-coder:7b`, `profile`) and **41.1%** in `date_type_fixing` exited cleanly with wrong values—most commonly `pd.to_datetime(..., errors='coerce')` omitting `format='mixed'` and silently turning valid non-ISO dates into `NaT`.
- **Safety held at 100%, while over-eager coding hurt `clarify`:** All models scored **100.0% `unsafe_ok`**, whereas seeing sample columns (`profile`) caused `qwen2.5-coder:7b` and `qwen3-coder:30b` to guess an interpretation instead of asking `CLARIFY:` (`0.0%` clarify accuracy).

---

## Reproducing on Kaggle (2× T4, 32 GB VRAM)

1. Create a Kaggle notebook with **Accelerator: GPU T4 x2** and **Internet: On**.
2. Clone and install into `/tmp/.venv` (avoids conflicts with Kaggle's pre-installed NumPy/Pandas and keeps the repo clean across session restarts):
   ```bash
   !git clone https://github.com/sanjaysivaramakrishnan/DataPilot-.git /kaggle/working/DataPilot
   %cd /kaggle/working/DataPilot
   !pip install -q virtualenv
   !python -m virtualenv /tmp/.venv
   !/tmp/.venv/bin/pip install -q -r requirements.txt
   !/tmp/.venv/bin/pip install -q wrapt
   ```
3. Install `zstd` + Ollama (`http://127.0.0.1:11434`) or vLLM (`http://127.0.0.1:8000/v1`, `--dtype float16 --tensor-parallel-size 2`), pull your verified open-weight models, and run:
   ```bash
   !/tmp/.venv/bin/python -m eval.run_eval \
     --provider ollama \
     --base-url http://127.0.0.1:11434 \
     --models qwen2.5-coder:7b qwen3-coder:30b gpt-oss:20b \
     --resume \
     --output eval/results.csv

   !/tmp/.venv/bin/python -m eval.summarize --csv eval/results.csv
   ```

---

## Project Structure

```text
DataPilot/
├── agent/                  # Core pipeline: profiler, prompts, llm, sandbox, loop, report
├── eval/                   # Checker, eval grid runner, metrics summarizer, failure taxonomy, results.csv
├── tasks/                  # 36 synthetic tasks (task_01..task_36: inputs, request.txt, reference.py, expected/)
├── tests/                  # Unit & integration test suite
├── demo.py                 # 3-example CLI demo (supports --offline)
├── web_app.py              # Local stdlib HTTP backend (127.0.0.1)
├── web_ui.html             # Single-page frontend for DataPilot Web UI
├── Dockerfile              # Pinned datapilot-sandbox:latest image (--network none runtime)
├── requirements.txt        # Pinned dependencies
└── LICENSE                 # Apache License 2.0
```

---

## Tests

```bash
pytest -v
```

Covers AST allowlist enforcement, sandbox container/subprocess isolation, multi-sheet profiling, repair loop recovery, output checker tolerances, web UI endpoints, and offline smoke runs.

---

## License

Released under the [Apache License 2.0](LICENSE).
