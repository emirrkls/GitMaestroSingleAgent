# Run artifacts (local only)

Agent runs write output here (`events.jsonl`, `patch.diff`, `run_meta.json`, etc.).
This directory is **gitignored** — reproduce runs locally with:

```bash
python -m solo run --repo owner/name --issue <id_or_url>
```

Cloned benchmark workspaces live under `runs/<task_id>/workspace/` and are never committed.
