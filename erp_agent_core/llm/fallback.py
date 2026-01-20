from __future__ import annotations

from typing import Any

from .base import ChatClient, ChatMessage


class FallbackChatClient(ChatClient):
    """Try primary client; on error fall back to a secondary client.

    Used by examples so demos remain runnable even when the remote gateway
    is unavailable (401/timeout/etc.).
    """

    def __init__(self, primary: ChatClient, fallback: ChatClient):
        self._primary = primary
        self._fallback = fallback

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            return self._primary.chat(messages, tools=tools, tool_choice=tool_choice, extra=extra)
        except Exception:
            return self._fallback.chat(messages, tools=tools, tool_choice=tool_choice, extra=extra)
