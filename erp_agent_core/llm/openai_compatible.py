from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import requests

from ..config import LLMProviderConfig
from .base import ChatClient, ChatMessage


class OpenAICompatibleChatClient(ChatClient):
    """OpenAI-compatible HTTP client.

    Assumes endpoints like:
    - POST {base_url}/v1/chat/completions
    """

    def __init__(self, cfg: LLMProviderConfig, *, timeout_s: float = 60.0):
        self._cfg = cfg
        self._timeout_s = timeout_s

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        base = str(self._cfg.base_url).rstrip("/")
        # Support both base_url with and without trailing "/v1".
        if base.endswith("/v1"):
            url = base + "/chat/completions"
        else:
            url = base + "/v1/chat/completions"

        payload: dict[str, Any] = {
            "model": self._cfg.model,
            "messages": [self._to_msg(m) for m in messages],
            **(self._cfg.params or {}),
        }
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if extra:
            payload.update(extra)

        headers = {"Authorization": f"Bearer {self._cfg.api_key}"}
        resp = requests.post(url, json=payload, headers=headers, timeout=self._timeout_s)
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _to_msg(m: ChatMessage) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": m.role}
        if m.content is not None:
            msg["content"] = m.content
        if m.name is not None:
            msg["name"] = m.name
        if m.tool_call_id is not None:
            msg["tool_call_id"] = m.tool_call_id
        if m.extra:
            # Allow passing provider-specific fields.
            msg.update(m.extra)
        return msg
