# Single-Agent Architecture

GitMaestroSingleAgent is the **Cursor-style baseline**: one `FixerAgent` with a direct tool loop.
GitMaestro (multi-agent) is the treatment arm for the paper comparison.

## Architecture

```
Issue / SWE-bench instance
  → SoloOrchestrator (setup only)
  → FixerAgent (DeepSeek tool calling)
       list_files | read_file | search_text | apply_edit | run_tests | finish
  → SWE-bench Docker harness (ground truth)
```

No Maestro conductor, PatchStrategist, scope validator, or SymbolRelocate.

## Run paper benchmark

```bash
python -m solo run \
  --benchmark-manifest benchmarks/swe_lite_final30.jsonl \
  --benchmark-instance pylint-dev__pylint-5859 \
  --config config.benchmark.swe.yaml
```

## Compare with multi-agent

Run the same instance on [GitMaestro](https://github.com/emirrkls/GitMaestro) with `config.benchmark.v5.yaml`, then compare exported patches or harness reports.

```bash
python scripts/compare_multi_vs_single.py
```

See [`results/final30_summary.json`](../results/final30_summary.json) for aggregate paper numbers.
