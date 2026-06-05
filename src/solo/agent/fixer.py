from __future__ import annotations

import json
from typing import Any, Callable

from solo.agent.json_utils import extract_json_object
from solo.agent.tool_schemas import TOOL_DEFINITIONS
from solo.agent.tools import ToolExecutor
from solo.config.settings import AppConfig
from solo.core.message import AgentEvent, new_correlation_id
from solo.core.state import RunState
from solo.policies.progress_tracker import ProgressTracker, progress_tracker_from_runtime
from solo.providers.llm.base import LLMProvider
from solo.providers.llm.chat_completions import ChatCompletionResult

SYSTEM_PROMPT = """You are a single autonomous software engineer fixing a GitHub issue or SWE-bench task.

You work alone in a tool loop: explore the repo, read files, apply minimal edits, run tests, finish.
There are no other agents and no handoffs.

Rules:
- Prefer small targeted edits; copy old_snippet verbatim from read_file (without line numbers).
- On benchmark runs, all FAIL_TO_PASS target tests must pass in the harness before finish commit_ready.
- FAIL_TO_PASS names are harness oracles — they may not exist in the repo yet. Do not spend turns searching for them.
- SWE-bench harness resets test files and applies a gold test patch at evaluation; fix production/source code first.
- Only edit test files when an existing test assertion conflicts with the correct fix (e.g. asserts old buggy behavior).
- When run_tests is called without a command, the FAIL_TO_PASS target suite is used automatically.
- On SWE-bench, only empty run_tests (harness) or pytest/unittest commands are allowed — never git log or shell debug.
- Do not read files outside the repository workspace (e.g. harness report.json paths).
- Run tests after material code changes; avoid repeating harness on an unchanged patch.
- If harness reports resolved=true, call finish(commit_ready) immediately.
- Use human_escalation only when the issue is too ambiguous to act safely.
- Use reject if you cannot produce a safe fix within the iteration budget.
"""

JSON_ACTION_PROMPT = """
Respond with ONE JSON object per turn (legacy mode). Allowed actions:
1) {"action": "list_files"}
2) {"action": "read_file", "path": "...", "start_line": 1, "end_line": 120}
3) {"action": "search_text", "query": "..."}
4) {"action": "apply_edit", "path": "...", "old_snippet": "...", "new_snippet": "..."}
5) {"action": "apply_unified_diff", "patch": "--- a/..."}
6) {"action": "run_tests", "command": "optional"}
7) {"action": "finish", "final_decision": "commit_ready|reject|human_escalation", ...}
"""


class FixerAgent:
    name = "Agent"

    def __init__(
        self,
        llm: LLMProvider,
        model: str,
        config: AppConfig,
        tools: ToolExecutor,
        log_event: Callable[[AgentEvent], None],
    ) -> None:
        self.llm = llm
        self.model = model
        self.config = config
        self.tools = tools
        self.log_event = log_event
        self.history: list[str] = []
        self.messages: list[dict[str, Any]] = []

    def run(self, state: RunState) -> dict[str, Any]:
        if self._use_tool_calling():
            return self._run_tool_calling(state)
        return self._run_json_actions(state)

    def _use_tool_calling(self) -> bool:
        if not self.config.runtime.use_tool_calling:
            return False
        chat = getattr(self.llm, "chat", None)
        return callable(chat)

    def _run_tool_calling(self, state: RunState) -> dict[str, Any]:
        issue_text = str(state.context.get("issue_text", ""))
        base_max = self.config.runtime.max_iterations
        effective_max = base_max
        progress = progress_tracker_from_runtime(self.config.runtime)

        self.messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self._build_initial_user_message(state, issue_text)},
        ]

        turn = 0
        while turn < effective_max:
            turn += 1
            state.iteration_count = turn
            state.context["progress"] = progress.summary()

            nudge = _compose_turn_nudge(turn, effective_max, progress)
            if nudge:
                self.messages.append({"role": "user", "content": nudge})

            if progress.should_early_stop(turn):
                state.decision_trace.append(f"Turn {turn}: early_stop ({progress.early_stop_reason})")
                return self._early_stop_reject(turn, progress, state)

            response: ChatCompletionResult = self.llm.chat(  # type: ignore[union-attr]
                model=self.model,
                messages=self.messages,
                tools=TOOL_DEFINITIONS,
            )
            self._log_llm_turn(turn, response, state.task_id)

            if response.tool_calls:
                assistant_msg = dict(response.assistant_message)
                if not assistant_msg:
                    assistant_msg = {
                        "role": "assistant",
                        "content": response.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments, ensure_ascii=True),
                                },
                            }
                            for tc in response.tool_calls
                        ],
                    }
                self.messages.append(assistant_msg)

                for tc in response.tool_calls:
                    state.decision_trace.append(f"Turn {turn}: tool={tc.name}")
                    self._log_action(turn, {"tool": tc.name, **tc.arguments}, state.task_id)
                    if tc.name == "finish":
                        finish = self._normalize_finish(tc.arguments)
                        self._log_observation(turn, {"ok": True, "finish": True}, state.task_id)
                        return finish
                    observation = self.tools.execute_tool_call(tc.name, tc.arguments)
                    progress.record_tool(tc.name, observation)
                    terminal = self._handle_test_observation(state, turn, observation, progress)
                    if terminal is not None:
                        self._log_observation(turn, observation, state.task_id)
                        return terminal
                    self._log_observation(turn, observation, state.task_id)
                    self.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id or f"call_{turn}",
                            "content": json.dumps(observation, ensure_ascii=True)[:12000],
                        }
                    )

                auto = self._maybe_auto_verify_patch(state, turn, effective_max, progress)
                if auto is not None:
                    return auto

                bonus = progress.try_grant_bonus(turn, effective_max)
                if bonus > 0:
                    effective_max += bonus
                    state.decision_trace.append(
                        f"Turn {turn}: progress bonus +{bonus} → max {effective_max}"
                    )
                progress.end_turn()
                continue

            if response.content:
                self.messages.append({"role": "assistant", "content": response.content})
                try:
                    action = extract_json_object(response.content)
                except ValueError:
                    progress.record_tool("_invalid_json", {"ok": False})
                    self.messages.append(
                        {
                            "role": "user",
                            "content": "Invalid JSON. Use tool_calls or a single JSON action object.",
                        }
                    )
                    progress.end_turn()
                    continue
                terminal = self._execute_json_action(turn, action, state, progress)
                if terminal is not None:
                    return terminal

                auto = self._maybe_auto_verify_patch(state, turn, effective_max, progress)
                if auto is not None:
                    return auto

                bonus = progress.try_grant_bonus(turn, effective_max)
                if bonus > 0:
                    effective_max += bonus
                    state.decision_trace.append(
                        f"Turn {turn}: progress bonus +{bonus} → max {effective_max}"
                    )
                progress.end_turn()

        auto = self._maybe_auto_verify_patch(state, turn, effective_max, progress, force=True)
        if auto is not None:
            return auto

        return self._budget_exhausted(turn, state, progress)

    def _run_json_actions(self, state: RunState) -> dict[str, Any]:
        issue_text = str(state.context.get("issue_text", ""))
        max_iter = self.config.runtime.max_iterations
        _, resolved_model = _split_model_prefix(self.model)

        for turn in range(1, max_iter + 1):
            state.iteration_count = turn
            prompt = self._build_json_prompt(issue_text=issue_text, state=state, turn=turn, max_turns=max_iter)
            nudge = _turn_budget_nudge(turn, max_iter)
            if nudge:
                prompt = f"{prompt}\n\n=== BUDGET ===\n{nudge}\n"
            response = self.llm.complete(model=self.model, prompt=prompt)

            try:
                action = extract_json_object(response.text)
            except ValueError as exc:
                obs = {"ok": False, "error": f"invalid_json:{exc}", "raw": response.text[:500]}
                self._log_action(turn, {"parse_error": True}, state.task_id)
                self._log_observation(turn, obs, state.task_id)
                self.history.append(f"TURN {turn} ASSISTANT: (invalid JSON)\nUSER: {obs}")
                continue

            terminal = self._execute_json_action(turn, action, state)
            if terminal is not None:
                return terminal

        return self._budget_exhausted(max_iter, state)

    def _execute_json_action(
        self,
        turn: int,
        action: dict[str, Any],
        state: RunState,
        progress: ProgressTracker | None = None,
    ) -> dict[str, Any] | None:
        self._log_action(turn, action, state.task_id)
        state.decision_trace.append(f"Turn {turn}: action={action.get('action')}")

        if str(action.get("action", "")).lower() == "finish":
            return self._normalize_finish(action)

        observation = self.tools.execute(action)
        action_name = str(action.get("action", "")).lower()
        if progress is not None:
            progress.record_tool(action_name, observation)
        if action_name == "run_tests" and observation.get("ok"):
            terminal = self._handle_test_observation(state, turn, observation, progress)
            if terminal is not None:
                self._log_observation(turn, observation, state.task_id)
                return terminal
        self._log_observation(turn, observation, state.task_id)
        self.history.append(
            f"TURN {turn} ASSISTANT:\n{json.dumps(action, ensure_ascii=True)}\n"
            f"USER (tool result):\n{_compact_observation(observation)}"
        )
        return None

    def _handle_test_observation(
        self,
        state: RunState,
        turn: int,
        observation: dict[str, Any],
        progress: ProgressTracker | None,
    ) -> dict[str, Any] | None:
        if not observation.get("ok"):
            return None
        state.context["test_result"] = {
            "command": observation.get("command"),
            "passed": observation.get("passed"),
            "exit_code": observation.get("exit_code"),
            "stdout": observation.get("stdout"),
            "stderr": observation.get("stderr"),
            "analysis": observation.get("analysis"),
        }
        if progress is not None:
            progress.mark_harness_turn(turn)
        auto_finish = self._maybe_auto_finish_from_harness(state, turn, observation)
        if auto_finish is not None:
            self._log_observation(turn, {"ok": True, "finish": True, "auto": True}, state.task_id)
            return auto_finish
        return None

    def _maybe_auto_verify_patch(
        self,
        state: RunState,
        turn: int,
        effective_max: int,
        progress: ProgressTracker,
        *,
        force: bool = False,
    ) -> dict[str, Any] | None:
        if not force and not progress.needs_auto_verify(turn, effective_max):
            return None
        if force and (progress.harness_resolved or progress.edits_ok < 1):
            return None
        state.decision_trace.append(f"Turn {turn}: auto run_tests (progress control)")
        self._log_action(turn, {"tool": "run_tests", "auto": True}, state.task_id)
        observation = self.tools.execute_tool_call("run_tests", {})
        progress.record_tool("run_tests", observation)
        terminal = self._handle_test_observation(state, turn, observation, progress)
        self._log_observation(turn, observation, state.task_id)
        if terminal is not None:
            return terminal
        self.messages.append(
            {
                "role": "user",
                "content": (
                    "=== AUTO VERIFY ===\n"
                    + json.dumps(observation, ensure_ascii=True)[:8000]
                    + "\n\nIf harness resolved=true, call finish(commit_ready)."
                ),
            }
        )
        return None

    def _early_stop_reject(
        self, turn: int, progress: ProgressTracker, state: RunState
    ) -> dict[str, Any]:
        state.context["progress"] = progress.summary()
        return {
            "final_decision": "reject",
            "commit_message": "chore: early stop (no progress)",
            "pr_body": "# PR Draft\n\nStopped early after explore phase with no edits.\n",
            "rationale": f"Turn {turn}: {progress.early_stop_reason}",
        }

    def _build_initial_user_message(self, state: RunState, issue_text: str) -> str:
        parts = [
            "=== ISSUE ===",
            issue_text[:6000],
            "",
            "=== WORKSPACE ===",
            state_workspace_hint(self.tools.workspace),
        ]
        benchmark_block = _benchmark_context_block(state)
        if benchmark_block:
            parts.extend(["", benchmark_block])
        baseline = state.context.get("test_baseline")
        if isinstance(baseline, dict):
            analysis = baseline.get("analysis")
            if isinstance(analysis, dict) and analysis.get("human_summary"):
                parts.extend(["", "=== BASELINE TEST ORACLE ===", str(analysis["human_summary"])])
        parts.append("")
        parts.append("Use tool_calls to act. Prefer read_file with line ranges on large files.")
        return "\n".join(parts)

    def _build_json_prompt(
        self, *, issue_text: str, state: RunState, turn: int, max_turns: int
    ) -> str:
        history_block = "\n\n".join(self.history[-12:]) if self.history else "(no prior turns)"
        benchmark_block = _benchmark_context_block(state)
        return (
            f"{SYSTEM_PROMPT}\n{JSON_ACTION_PROMPT}\n\n"
            f"=== ISSUE ===\n{issue_text[:6000]}\n\n"
            f"=== WORKSPACE ===\n{state_workspace_hint(self.tools.workspace)}\n\n"
            f"{benchmark_block}\n\n"
            f"TURN: {turn} / {max_turns}\n\n"
            f"=== HISTORY ===\n{history_block}\n\n"
            "Respond with the next JSON action only."
        )

    def _normalize_finish(self, action: dict[str, Any]) -> dict[str, Any]:
        decision = str(action.get("final_decision", "reject")).strip()
        if decision not in ("commit_ready", "reject", "human_escalation"):
            decision = "reject"
        return {
            "final_decision": decision,
            "commit_message": str(action.get("commit_message", "chore: solo agent finish")),
            "pr_body": str(action.get("pr_body", "# PR Draft\n\nNo body provided.\n")),
            "rationale": str(action.get("rationale", "")),
        }

    def _maybe_auto_finish_from_harness(
        self, state: RunState, turn: int, observation: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not self.config.runtime.auto_finish_on_harness_pass:
            return None
        if not _harness_resolved(observation):
            return None
        state.decision_trace.append(f"Turn {turn}: auto-finish (harness resolved)")
        return self._normalize_finish(
            {
                "final_decision": "commit_ready",
                "commit_message": "fix: resolve SWE-bench harness target tests",
                "pr_body": "# PR Draft\n\nAuto-finished after SWE-bench harness reported resolved.\n",
                "rationale": "Harness resolved=true; auto_finish_on_harness_pass enabled.",
            }
        )

    def _budget_exhausted(
        self,
        max_iter: int,
        state: RunState | None = None,
        progress: ProgressTracker | None = None,
    ) -> dict[str, Any]:
        if state is not None and progress is not None:
            state.context["progress"] = progress.summary()
        if state is not None and self.config.runtime.auto_finish_on_harness_pass:
            test_result = state.context.get("test_result")
            if isinstance(test_result, dict) and _harness_resolved(test_result):
                state.decision_trace.append("Budget exhausted but harness already resolved → commit_ready")
                return self._normalize_finish(
                    {
                        "final_decision": "commit_ready",
                        "commit_message": "fix: resolve SWE-bench harness target tests",
                        "pr_body": "# PR Draft\n\nFinished at iteration budget after harness resolved.\n",
                        "rationale": f"Exceeded max_iterations={max_iter} but harness was already resolved.",
                    }
                )
        progress_note = ""
        if progress is not None:
            progress_note = (
                f" phase={progress.phase} edits_ok={progress.edits_ok}"
                f" bonus={progress.bonus_granted}"
            )
        return {
            "final_decision": "reject",
            "commit_message": "chore: iteration budget exhausted",
            "pr_body": "# PR Draft\n\nSingle agent hit max_iterations without finish.\n",
            "rationale": f"Exceeded max_iterations={max_iter}{progress_note}",
        }

    def _log_llm_turn(self, turn: int, response: ChatCompletionResult, task_id: str) -> None:
        self.log_event(
            AgentEvent(
                task_id=task_id,
                correlation_id=new_correlation_id(),
                sender="LLM",
                receiver="Agent",
                type="observation",
                content={
                    "turn": turn,
                    "content": (response.content or "")[:500],
                    "tool_calls": [tc.name for tc in response.tool_calls],
                },
            )
        )

    def _log_action(self, turn: int, action: dict[str, Any], task_id: str) -> None:
        self.log_event(
            AgentEvent(
                task_id=task_id,
                correlation_id=new_correlation_id(),
                sender="Agent",
                receiver="Tool",
                type="action",
                content={"turn": turn, **action},
            )
        )

    def _log_observation(self, turn: int, observation: dict[str, Any], task_id: str) -> None:
        self.log_event(
            AgentEvent(
                task_id=task_id,
                correlation_id=new_correlation_id(),
                sender="Environment",
                receiver="Agent",
                type="observation",
                content={"turn": turn, **observation},
            )
        )


def _harness_resolved(observation: dict[str, Any]) -> bool:
    analysis = observation.get("analysis")
    if isinstance(analysis, dict) and analysis.get("backend") == "swebench":
        return bool(analysis.get("resolved"))
    stdout = str(observation.get("stdout") or "")
    if '"backend": "swebench"' in stdout and '"resolved": true' in stdout:
        return True
    return False


def _compose_turn_nudge(turn: int, effective_max: int, progress: ProgressTracker) -> str | None:
    parts: list[str] = []
    progress_msg = progress.prompt_nudge(turn, effective_max)
    if progress_msg:
        parts.append(progress_msg)
    budget_msg = _turn_budget_nudge(turn, effective_max)
    if budget_msg:
        parts.append(budget_msg)
    return "\n\n".join(parts) if parts else None


def _turn_budget_nudge(turn: int, max_iter: int) -> str | None:
    remaining = max_iter - turn + 1
    if remaining > 5:
        return None
    return (
        f"TURN {turn}/{max_iter} — {remaining} turn(s) remaining. "
        "If SWE-bench harness already reported resolved=true, call finish(commit_ready) now. "
        "Otherwise apply a minimal fix and run_tests (defaults to FAIL_TO_PASS targets)."
    )


def _benchmark_context_block(state: RunState) -> str:
    scenario = state.context.get("benchmark_scenario")
    if not isinstance(scenario, dict):
        return ""
    targets = scenario.get("test_targets") or []
    if not isinstance(targets, list):
        return ""
    lines = [
        "=== BENCHMARK TARGET TESTS (FAIL_TO_PASS — harness oracle) ===",
        "These names define what must pass after your patch. They may NOT exist in the repo yet.",
        "SWE-bench harness injects gold test changes at eval time — do not search for missing tests.",
        "Strategy: (1) fix src/ from the issue, (2) update tests only if existing assertions block the fix,",
        "(3) verify with run_tests() and no command (official harness).",
    ]
    for target in targets[:12]:
        lines.append(f"- {target}")
    return "\n".join(lines)


def state_workspace_hint(workspace: Any) -> str:
    root = str(workspace)
    return f"Repository root: {root}\nUse list_files to explore; read_file supports start_line/end_line."


def _compact_observation(observation: dict[str, Any]) -> str:
    return json.dumps(observation, ensure_ascii=True)[:3500]


def _split_model_prefix(model: str) -> tuple[str | None, str]:
    head, sep, tail = model.partition("/")
    if sep and head.lower() in {"local", "ollama", "nvidia", "deepseek"}:
        return head.lower(), tail.strip()
    return None, model
