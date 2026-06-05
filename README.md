# GitMaestro Single-Agent

Assignment #3 baseline: **one autonomous agent** fixes GitHub issues via a **tool loop** (not role-based multi-agent orchestration).

## Architecture

- **One** `FixerAgent` with a single system prompt and growing conversation history
- Tools: `list_files`, `read_file`, `search_text`, `apply_edit`, `run_tests`, `finish`
- No Analyst / Scout / Surgeon / Critic / Scribe agents

Compare with multi-agent [GitMaestro](https://github.com/emirrkls/GitMaestro).

## CLI

```bash
pip install -e .
python -m solo run --repo owner/name --issue <id_or_url>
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

- `events.jsonl` — `Agent` ↔ `Tool` / `Environment` (not multi-agent senders)
- `run_meta.json` — `system_mode: single_agent`
- `patch.diff`, `test_report.md`, `commit_message.txt`, `pr_draft.md`
- `score.json` — complexity only (no movement graph)

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py"
```

## Evaluation

```bash
python scripts/evaluate_runs.py
```
