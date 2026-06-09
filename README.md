# GitMaestro Single-Agent

Single-agent baseline for the study **Orchestration Tax in Agentic Program Repair** (FMV Işık University).
One `FixerAgent` repairs GitHub issues via a native **tool loop** (Cursor-style), without role-based multi-agent orchestration.

Companion multi-agent system: [GitMaestro](https://github.com/emirrkls/GitMaestro).

## Paper and results

- PDF: [`paper/GitMaestro_Final.pdf`](paper/GitMaestro_Final.pdf)
- Source: [`paper/gitmaestro_final.tex`](paper/gitmaestro_final.tex) (IEEE conference format)
- **30 SWE-bench Lite instances** (`benchmarks/swe_lite_final10.jsonl` + `final10b` + `final10c`, merged as `swe_lite_final30.jsonl`)
- Model: `deepseek-v4-flash` (`config.benchmark.swe.yaml`)
- **Harness resolved:** 16/30 (53%) vs multi-agent 6/30 (20%)
- Summary: [`results/final30_summary.json`](results/final30_summary.json)

## Architecture

- **One** `FixerAgent` with a single system prompt and growing conversation history
- Tools: `list_files`, `read_file`, `search_text`, `apply_edit`, `run_tests`, `finish`
- No Analyst / Scout / Surgeon / Critic / Scribe agents

## Setup

```bash
pip install -e .
cp .env.example .env   # set DEEPSEEK_API_KEY
```

## CLI

```bash
# Ad-hoc GitHub issue
python -m solo run --repo owner/name --issue <id_or_url>

# SWE-bench Lite instance (paper benchmark)
python -m solo run \
  --benchmark-manifest benchmarks/swe_lite_final30.jsonl \
  --benchmark-instance pylint-dev__pylint-5859 \
  --config config.benchmark.swe.yaml
```

Dry-run (no API keys):

```bash
# config.yaml: runtime.mock_llm: true
python -m solo run --repo octo/demo --issue bug-12345
```

Local Ollama:

```bash
python -m solo run --repo owner/name --issue 3 --config config.ollama.yaml
```

## Artifacts (`runs/<task_id>/`)

Local only (gitignored). Each run writes:

- `events.jsonl`, `run_meta.json` (`system_mode: single_agent`)
- `patch.diff`, `test_report.md`, `commit_message.txt`, `pr_draft.md`
- `score.json` — complexity only (no movement graph)

## Evaluation

Export predictions and evaluate with the official SWE-bench harness (Docker):

```bash
python scripts/export_benchmark_predictions.py \
  --manifest benchmarks/swe_lite_final30.jsonl \
  --output runs/final30_solo_predictions.jsonl \
  --model-name gitmaestro-solo-final30

python -m swebench.harness.run_evaluation \
  --dataset_name SWE-bench/SWE-bench_Lite \
  --split test \
  --predictions_path runs/final30_solo_predictions.jsonl \
  --max_workers 2 \
  --run_id gitmaestro-solo-final30
```

Summarize local runs:

```bash
python scripts/evaluate_runs.py
```

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py"
```
