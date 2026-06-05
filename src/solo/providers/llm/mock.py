from __future__ import annotations

import json
import re
import uuid

from solo.providers.llm.base import LLMResponse, ToolCall
from solo.providers.llm.chat_completions import ChatCompletionResult


class MockLLMProvider:
    """Deterministic mock for dry-runs: drives the tool loop without a real model."""

    def complete(self, *, model: str, prompt: str) -> LLMResponse:
        turn_match = re.search(r"TURN:\s*(\d+)", prompt)
        turn = int(turn_match.group(1)) if turn_match else 1

        if turn == 1:
            payload = {"action": "list_files"}
        elif turn == 2:
            payload = {
                "action": "finish",
                "final_decision": "commit_ready",
                "commit_message": "fix: mock patch for dry-run",
                "pr_body": "## Summary\nMock single-agent dry run completed.\n",
                "rationale": "Mock LLM finished after listing workspace files.",
            }
        else:
            payload = {
                "action": "finish",
                "final_decision": "reject",
                "commit_message": "chore: mock iteration limit",
                "pr_body": "# PR Draft\n\nMock reject after extra turns.\n",
                "rationale": "Mock LLM exhausted scripted actions.",
            }

        return LLMResponse(text=json.dumps(payload, ensure_ascii=True), model=model)

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, object]],
        tools: list[dict[str, object]] | None = None,
    ) -> ChatCompletionResult:
        turn = sum(1 for m in messages if m.get("role") == "assistant") + 1
        if turn == 1:
            return ChatCompletionResult(
                content="",
                tool_calls=[
                    ToolCall(id=f"call_{uuid.uuid4().hex[:8]}", name="list_files", arguments={})
                ],
                model=model,
                assistant_message={"role": "assistant", "content": ""},
            )
        return ChatCompletionResult(
            content="",
            tool_calls=[
                ToolCall(
                    id=f"call_{uuid.uuid4().hex[:8]}",
                    name="finish",
                    arguments={
                        "final_decision": "commit_ready",
                        "commit_message": "fix: mock patch for dry-run",
                        "pr_body": "## Summary\nMock single-agent dry run completed.\n",
                        "rationale": "Mock LLM finished after listing workspace files.",
                    },
                )
            ],
            model=model,
            assistant_message={"role": "assistant", "content": ""},
        )
