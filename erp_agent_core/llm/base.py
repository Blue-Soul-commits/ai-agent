from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str | None = None
    name: str | None = None
    tool_call_id: str | None = None
    # If you want to pass structured content, keep it in extra.
    extra: dict[str, Any] | None = None


class ChatClient(Protocol):
    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run a chat request and return the raw provider response dict."""
        raise NotImplementedError

