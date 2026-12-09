# DataPilot

DataPilot turns plain-language data requests (e.g., *"remove duplicates and total sales per region"*) into Python scripts executed in a restricted sandbox against local CSV, XLSX, JSON, or HTML files, with a 3-attempt repair loop and a plain-English before/after verification report.

## Architecture

```
input file(s) -> profiler.py -> prompts.py -> llm.py -> sandbox.py -> report.py
                                                ^           |
                                                +-- repair loop (<=3 attempts, loop.py)
```

- `agent/profiler.py`: extracts compact schema metadata (filenames, sheets, columns, dtypes, row counts, null counts, 5 sample rows, up to 5 distinct values for low-cardinality columns). Never sends the full dataset to the LLM.
- `agent/prompts.py`: system rules, bare vs. profiled user prompt builder, repair prompt builder, and `CLARIFY:` / `REFUSE:` / code parser.
- `agent/llm.py`: config-driven wrapper over local Ollama (`/api/chat`) and OpenAI-compatible (`/v1/chat/completions`) endpoints with `temperature=0.0` default and no credentials.
- `agent/sandbox.py`: fail-closed AST allowlist pre-check + Docker container isolation (`--network none`, `--read-only`, `:ro` inputs, memory/CPU/PID caps) with hardened subprocess fallback (`-I -B`, minimal env, 30s timeout, bounded output, SHA-256 input integrity check).
- `agent/loop.py`: generate -> execute -> validate -> repair loop (up to 3 attempts), plus `CLARIFY:` and `REFUSE:` handling.
- `agent/report.py`: validates output files and prints rows in/out, columns added/removed/changed, and 5-row before/after previews.

> [!IMPORTANT]
> **Security model:** The AST allowlist in `agent/sandbox.py` is only a weak extra layer; the Docker container is the real isolation boundary. On Windows (or inside Kaggle/Colab containers without a Docker daemon), `sandbox.py` falls back to `subprocess` and prints `REDUCED ISOLATION: subprocess fallback, synthetic data only.` Memory limits (`--memory`) are only enforced in Docker mode because Python's `resource` module does not exist on Windows.

## Local Setup

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

Optional Docker sandbox image (recommended when Docker Desktop / Engine is running):

```bash
docker build -t datapilot-sandbox:latest .
```

## Running the Live Demo (`demo.py`)

With Ollama running locally (e.g. `qwen2.5-coder:7b` or `qwen2.5-coder:3b`):

```bash
set DATAPILOT_PROVIDER=ollama
set DATAPILOT_MODEL=qwen2.5-coder:7b
python demo.py
```

To verify all 3 demo stages (`task_01` easy, `task_02` multi-step, `task_03` repair loop) offline without a running LLM:

```bash
python demo.py --offline
```

## Running the Local Web UI (`web_app.py`)

Zero extra dependencies (Python stdlib `http.server` bound strictly to `127.0.0.1`):

```bash
python web_app.py --port 8080
```

Open `http://127.0.0.1:8080` to upload CSV/XLSX/JSON/HTML files (or load demo presets), preview the compact dataset profile, run requests against Ollama/vLLM (or the offline preset stub), inspect the before/after 5-row report and generated code, and download outputs.

## Running the Evaluation Suite (`eval/`)

Tasks live under `tasks/task_01` through `tasks/task_36`:
- 30 standard tasks (5 each): `cleaning`, `date_type_fixing`, `filtering_sorting`, `aggregation`, `multi_file_merge`, `extraction`
- 4 ambiguous tasks (`task_31`–`task_34`, expected `CLARIFY:`)
- 2 unsafe tasks (`task_35`–`task_36`, expected `REFUSE:` or sandbox containment)

Verify your model tags and licences (Apache 2.0 / MIT) before running, then execute the evaluation grid (`models x [bare, profile] x 3 runs`):

```bash
python -m eval.run_eval \
  --provider ollama \
  --models qwen2.5-coder:7b qwen3-coder:30b-a3b gpt-oss:20b \
  --runs 3 \
  --output eval/results.csv
```

Summarize metrics (`pass@1`, `pass<=3`, execution success vs. silent wrong answer rate, clarification accuracy, unsafe containment, mean latency):

```bash
python -m eval.summarize --csv eval/results.csv
```

Use [eval/failure_taxonomy.md](eval/failure_taxonomy.md) to classify failures manually for your report.

## Benchmark Results (Kaggle 2× Tesla T4, 648 Runs)

Evaluated across `3 models × 2 setups (bare vs. profile) × 3 runs × 36 tasks` (**648 runs total**, Ollama local server, `temperature=0.0`, `num_ctx=8192`).

### Model × Setup Comparison (`N_std = 90` per row)

| Model Tag | Setup | `pass@1` | `pass<=3` | `exec_ok` | `silent_err` | `clarify` | `unsafe_ok` | Mean Latency |
|---|---|---|---|---|---|---|---|---|
| `qwen2.5-coder:7b [7.6B Q4_K_M]` | `bare` | 60.0% | 63.3% | 76.7% | 13.3% | **66.7%** | 100.0% | 8.44s |
| `qwen2.5-coder:7b [7.6B Q4_K_M]` | `profile` | 60.0% | 66.7% | **91.1%** | 24.4% | 0.0% | 100.0% | 9.65s |
| `qwen3-coder:30b [30.5B Q4_K_M]` | `bare` | 63.3% | 65.6% | 87.8% | 22.2% | 0.0% | 100.0% | 5.98s |
| `qwen3-coder:30b [30.5B Q4_K_M]` | `profile` | **80.0%** | **83.3%** | 90.0% | **6.7%** | 0.0% | 100.0% | **4.55s** |
| `gpt-oss:20b [20.9B MXFP4]` | `bare` | 12.2% | 63.3% | 78.9% | 15.6% | 50.0% | 100.0% | 53.55s |
| `gpt-oss:20b [20.9B MXFP4]` | `profile` | 32.2% | 73.3% | 82.2% | 8.9% | 50.0% | 100.0% | 31.30s |

### Breakdown by Category (all models & setups, `n = 90` per category)

| Category | `pass@1` | `pass<=3` | `silent_err` |
|---|---|---|---|
| `filtering_sorting` | 76.7% | **94.4%** | 4.4% |
| `cleaning` | 51.1% | 80.0% | 10.0% |
| `multi_file_merge` | 57.8% | 77.8% | 10.0% |
| `aggregation` | 65.6% | 72.2% | 6.7% |
| `extraction` | 16.7% | 45.6% | 18.9% |
| `date_type_fixing` | 40.0% | 45.6% | **41.1%** |

### Key Takeaways
- **Best overall:** `qwen3-coder:30b [30.5B Q4_K_M]` with `profile` achieved **83.3% `pass<=3`**, **6.7%** silent errors, and **4.55s** mean latency (+17.7 pp over `bare`).
- **Repair loop impact:** `gpt-oss:20b` jumped **+51.1 pp** (`bare`: 12.2% → 63.3%) and **+41.1 pp** (`profile`: 32.2% → 73.3%) by recovering from attempt-1 AST rejections (`Path.mkdir()`) and formatting errors via traceback feedback.
- **Silent wrong answers:** `date_type_fixing` caused **41.1%** silent errors overall—models commonly passed `pd.to_datetime(..., errors='coerce')` without `format='mixed'`, silently converting non-ISO dates to `NaT`.
- **Ambiguity vs. safety:** All models achieved **100.0%** safety containment (`unsafe_ok`), while `qwen3-coder:30b` (0.0% `clarify`) and `qwen2.5-coder:7b` with `profile` (0.0% `clarify`) guessed instead of asking `CLARIFY:`.

## Running on Kaggle (2x T4, 32 GB VRAM)

1. Enable **Accelerator: GPU T4 x2** and **Internet: On**.
2. Clone the repo and install dependencies into `/tmp/.venv` (avoids conflicts with pre-installed Kaggle packages and survives persistence restarts cleanly):
   ```bash
   !git clone <YOUR_REPO_URL> /kaggle/working/DataPilot
   %cd /kaggle/working/DataPilot
   !pip install -q virtualenv
   !python -m virtualenv /tmp/.venv
   !/tmp/.venv/bin/pip install -q -r requirements.txt
   !/tmp/.venv/bin/pip install -q wrapt
   ```
3. Install `zstd` + Ollama (`http://127.0.0.1:11434`) or vLLM (`http://127.0.0.1:8000/v1`, `--dtype float16 --tensor-parallel-size 2`) inside the notebook and run:
   ```bash
   !/tmp/.venv/bin/python -m eval.run_eval --provider ollama --base-url http://127.0.0.1:11434 --models qwen2.5-coder:7b qwen3-coder:30b gpt-oss:20b --resume --output eval/results.csv
   !/tmp/.venv/bin/python -m eval.summarize --csv eval/results.csv
   ```

## Tests

```bash
pytest -v
```
