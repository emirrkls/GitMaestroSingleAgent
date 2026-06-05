from __future__ import annotations

from solo.providers.llm.chat_completions import OpenAICompatProvider

# Backward-compatible alias used by factory.py
NvidiaProvider = OpenAICompatProvider

__all__ = ["NvidiaProvider", "OpenAICompatProvider"]
