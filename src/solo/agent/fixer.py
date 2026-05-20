from __future__ import annotations

from typing import Any, Callable

from solo.agent.json_utils import extract_json_object
from solo.agent.tools import ToolExecutor
from solo.config.settings import AppConfig
from solo.core.message import AgentEvent, new_correlation_id
from solo.core.state import RunState
from solo.providers.llm.base import LLMProvider

SYSTEM_PROMPT = """You are a single autonomous software engineer agent fixing a GitHub issue.

You work alone: analyze the issue, explore the repository, apply minimal edits, run tests, and finish.
There are no other agents. Do not ask for handoffs.

Respond with ONE JSON object per turn (no markdown prose outside JSON). Allowed actions:

1) {"action": "list_files"}
2) {"action": "read_file", "path": "relative/path.py"}
3) {"action": "search_text", "query": "symbol_or_keyword"}
4) {"action": "apply_edit", "path": "file.py", "old_snippet": "exact lines from file", "new_snippet": "replacement"}
5) {"action": "run_tests", "command": "python -m unittest ..."}  (command optional)
6) {"action": "finish",
     "final_decision": "commit_ready" | "reject" | "human_escalation",
     "commit_message": "...",
     "pr_body": "...",
     "rationale": "..."}

Rules:
- Prefer small, targeted snippet edits; old_snippet must match the file exactly once.
- Run tests before finish when you changed code.
- Use human_escalation only if the issue is too ambiguous to act safely.
- Use reject if you cannot produce a safe fix.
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

    def run(self, state: RunState) -> dict[str, Any]:
        issue_text = str(state.context.get("issue_text", ""))
        max_iter = self.config.runtime.max_iterations

        for turn in range(1, max_iter + 1):
            state.iteration_count = turn
            prompt = self._build_prompt(issue_text=issue_text, turn=turn, max_turns=max_iter)
            response = self.llm.complete(model=self.model, prompt=prompt)

            try:
                action = extract_json_object(response.text)
            except ValueError as exc:
                obs = {"ok": False, "error": f"invalid_json:{exc}", "raw": response.text[:500]}
                self._log_action(turn, {"parse_error": True}, state.task_id)
                self._log_observation(turn, obs, state.task_id)
                self.history.append(f"TURN {turn} ASSISTANT: (invalid JSON)\nUSER: {obs}")
                continue

            self._log_action(turn, action, state.task_id)
            state.decision_trace.append(f"Turn {turn}: action={action.get('action')}")

            if str(action.get("action", "")).lower() == "finish":
                return self._normalize_finish(action)

            observation = self.tools.execute(action)
            if str(action.get("action", "")).lower() == "run_tests" and observation.get("ok"):
                state.context["test_result"] = {
                    "command": observation.get("command"),
                    "passed": observation.get("passed"),
                    "exit_code": observation.get("exit_code"),
                    "stdout": observation.get("stdout"),
                    "stderr": observation.get("stderr"),
                }
            self._log_observation(turn, observation, state.task_id)
            self.history.append(
                f"TURN {turn} ASSISTANT:\n{response.text.strip()}\n"
                f"USER (tool result):\n{_compact_observation(observation)}"
            )

        return {
            "final_decision": "reject",
            "commit_message": "chore: iteration budget exhausted",
            "pr_body": "# PR Draft\n\nSingle agent hit max_iterations without finish.\n",
            "rationale": f"Exceeded max_iterations={max_iter}",
        }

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

    def _build_prompt(self, issue_text: str, turn: int, max_turns: int) -> str:
        history_block = "\n\n".join(self.history[-12:]) if self.history else "(no prior turns)"
        return (
            f"{SYSTEM_PROMPT}\n\n"
            f"=== ISSUE ===\n{issue_text[:6000]}\n\n"
            f"=== WORKSPACE ===\n{state_workspace_hint(self.tools.workspace)}\n\n"
            f"TURN: {turn} / {max_turns}\n\n"
            f"=== HISTORY ===\n{history_block}\n\n"
            "Respond with the next JSON action only."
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


def state_workspace_hint(workspace: Any) -> str:
    root = str(workspace)
    return f"Repository root: {root}\nUse list_files to explore."


def _compact_observation(observation: dict[str, Any]) -> str:
    import json

    return json.dumps(observation, ensure_ascii=True)[:3500]
