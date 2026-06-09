# Multi-Agent vs Single-Agent Comparison

Paper: **Orchestration Tax in Agentic Program Repair** — 30 SWE-bench Lite instances, `deepseek-v4-flash`.

| Metric | GitMaestro (multi) | GitMaestroSingleAgent (solo) |
|--------|-------------------:|-----------------------------:|
| Harness resolved | 6/30 (20%) | 16/30 (53%) |
| `commit_ready` | 0/30 | 21/30 |
| Material patch | 20/30 | 29/30 |
| `human_escalation` | 27/30 | 0/30 |

Configs: `GitMaestro/config.benchmark.v5.yaml` vs `config.benchmark.swe.yaml`.

Manifests: `benchmarks/swe_lite_final30.jsonl` (same instance set in both repos).

Full analysis: [`paper/gitmaestro_final.tex`](../paper/gitmaestro_final.tex).
