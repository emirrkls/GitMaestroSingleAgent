from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from solo.providers.llm.base import LLMResponse, ToolCall

_MAX_RETRIES = 5
_INITIAL_BACKOFF = 4.0
_BACKOFF_MULTIPLIER = 2.0
_RETRYABLE_CODES = {429, 500, 502, 503, 504}


@dataclass(slots=True)
class ChatCompletionResult:
    content: str
    tool_calls: list[ToolCall]
    model: str
    assistant_message: dict[str, Any] = field(default_factory=dict)


class OpenAICompatProvider:
    """OpenAI-compatible chat completions with optional tool calling (DeepSeek, NVIDIA)."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.deepseek.com/v1",
        timeout_seconds: int = 90,
        max_tokens: int = 4096,
        log_label: str = "openai",
        max_retries: int = _MAX_RETRIES,
        initial_backoff: float = _INITIAL_BACKOFF,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max(256, int(max_tokens))
        self.log_label = log_label.strip() or "openai"
        self.max_retries = max(0, int(max_retries))
        self.initial_backoff = max(0.5, float(initial_backoff))

    def complete(self, *, model: str, prompt: str) -> LLMResponse:
        result = self.chat(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            tools=None,
        )
        if result.tool_calls:
            payload = {
                "action": result.tool_calls[0].name,
                **result.tool_calls[0].arguments,
            }
            return LLMResponse(text=json.dumps(payload, ensure_ascii=True), model=model)
        return LLMResponse(text=result.content or "{}", model=model)

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, object]] | None = None,
    ) -> ChatCompletionResult:
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": self.max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        raw_payload = json.dumps(payload).encode("utf-8")
        backoff = self.initial_backoff
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            request = urllib.request.Request(
                url=url,
                data=raw_payload,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    raw = response.read().decode("utf-8")
                return _parse_chat_response(json.loads(raw or "{}"), model=model)
            except urllib.error.HTTPError as exc:
                detail = _read_http_error(exc)
                if exc.code in _RETRYABLE_CODES and attempt < self.max_retries:
                    _log_retry(self.log_label, exc.code, attempt, self.max_retries, backoff)
                    time.sleep(backoff)
                    backoff *= _BACKOFF_MULTIPLIER
                    last_exc = RuntimeError(f"{self.log_label} HTTP error: {exc.code} body={detail}")
                    continue
                raise RuntimeError(f"{self.log_label} HTTP error: {exc.code} body={detail}") from exc
            except urllib.error.URLError as exc:
                if attempt < self.max_retries:
                    _log_retry(self.log_label, "network", attempt, self.max_retries, backoff)
                    time.sleep(backoff)
                    backoff *= _BACKOFF_MULTIPLIER
                    last_exc = RuntimeError(f"{self.log_label} network error: {exc.reason}")
                    continue
                raise RuntimeError(f"{self.log_label} network error: {exc.reason}") from exc
            except (TimeoutError, OSError) as exc:
                if attempt < self.max_retries:
                    _log_retry(self.log_label, "timeout", attempt, self.max_retries, backoff)
                    time.sleep(backoff)
                    backoff *= _BACKOFF_MULTIPLIER
                    last_exc = RuntimeError(f"{self.log_label} timeout/OS error: {exc}")
                    continue
                raise RuntimeError(f"{self.log_label} timeout/OS error: {exc}") from exc

        raise last_exc or RuntimeError(f"{self.log_label} provider: max retries exhausted.")


def _parse_chat_response(payload: dict[str, Any], *, model: str) -> ChatCompletionResult:
    choices = payload.get("choices", [])
    if not isinstance(choices, list) or not choices:
        return ChatCompletionResult(content="", tool_calls=[], model=model)
    first = choices[0]
    if not isinstance(first, dict):
        return ChatCompletionResult(content="", tool_calls=[], model=model)
    message = first.get("message", {})
    if not isinstance(message, dict):
        return ChatCompletionResult(content="", tool_calls=[], model=model)

    content = str(message.get("content") or "")
    tool_calls: list[ToolCall] = []
    raw_calls = message.get("tool_calls")
    if isinstance(raw_calls, list):
        for entry in raw_calls:
            if not isinstance(entry, dict):
                continue
            fn = entry.get("function")
            if not isinstance(fn, dict):
                continue
            name = str(fn.get("name", "")).strip()
            args_raw = fn.get("arguments", "{}")
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else dict(args_raw)
            except (json.JSONDecodeError, TypeError, ValueError):
                args = {}
            if not isinstance(args, dict):
                args = {}
            tool_calls.append(
                ToolCall(
                    id=str(entry.get("id", "")),
                    name=name,
                    arguments=args,
                )
            )
    assistant_message = dict(message)
    return ChatCompletionResult(
        content=content,
        tool_calls=tool_calls,
        model=model,
        assistant_message=assistant_message,
    )


def _read_http_error(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read().decode("utf-8", errors="replace")[:1200]
    except OSError:
        return "(no response body)"


parse_chat_response = _parse_chat_response


def _log_retry(label: str, code: object, attempt: int, max_retries: int, backoff: float) -> None:
    print(
        f"[{label}] {code} on attempt {attempt + 1}/{max_retries + 1}; "
        f"retrying in {backoff:.0f}s ...",
        file=sys.stderr,
    )
