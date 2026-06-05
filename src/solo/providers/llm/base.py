from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(slots=True)
class LLMResponse:
    text: str
    model: str


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


class LLMProvider(Protocol):
    def complete(self, *, model: str, prompt: str) -> LLMResponse:
        ...

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, object]] | None = None,
    ) -> Any:
        ...
