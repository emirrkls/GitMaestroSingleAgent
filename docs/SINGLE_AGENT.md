# Single-Agent Radical Simplification

GitMaestroSingleAgent is the **Cursor-style baseline**: one `FixerAgent` with a direct tool loop.
GitMaestro (multi-agent) is the treatment arm for A/B comparison.

## Architecture

```
Issue / SWE-bench instance
  → SoloOrchestrator (setup only)
  → FixerAgent (DeepSeek tool calling)
       list_files | read_file | search_text | apply_edit | apply_unified_diff | run_tests | finish
  → SWE-bench Docker harness (ground truth)
```

No Maestro conductor, PatchStrategist, scope validator, or SymbolRelocate.

## DeepSeek tool calling

DeepSeek supports OpenAI-compatible [tool calls](https://api-docs.deepseek.com/guides/tool_calls):

1. Send `tools` + `messages` to `POST /v1/chat/completions`
2. Model returns `message.tool_calls` (function name + JSON arguments)
3. Execute tools locally; append `{role: tool, tool_call_id, content}` messages
4. Repeat until `finish` tool or iteration budget

Set `runtime.use_tool_calling: true` (default). Legacy JSON-in-text mode remains as fallback when `use_tool_calling: false`.

**Thinking mode** (reasoning) is separate from tool calls in DeepSeek V3.2+; this profile uses non-thinking tool mode for predictable latency.

## Run benchmark

```powershell
cd GitMaestroSingleAgent
python -m solo run `
  --benchmark-manifest benchmarks/swe_lite_pilot27.jsonl `
  --benchmark-instance pylint-dev__pylint-5859 `
  --config config.benchmark.swe.yaml
```

## A/B compare (from GitMaestro repo)

```powershell
cd GitMaestro
.\scripts\run_swe_compare.ps1 -Manifest benchmarks/swe_lite_pilot27.jsonl `
  -MultiConfig config.benchmark.v5.yaml `
  -SingleConfig config.benchmark.swe.yaml `
  -Only @("pylint-dev__pylint-5859")
```

Summaries:

- Multi: `GitMaestro/runs/swe_lite_pilot_summary.tsv`
- Single: `GitMaestroSingleAgent/runs/swe_lite_solo_pilot_summary.tsv`

## Course report angle

Measure resolve rate, steps, tokens, and failure taxonomy for:

- **Hypothesis:** multi-agent orchestration adds capability loss (scope/snippet/explore drift) vs single tool-loop agent on the same model + harness.
