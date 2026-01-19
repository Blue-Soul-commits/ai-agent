from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ..llm.base import ChatClient, ChatMessage
from .intent import Intent
from .prompts import INTENT_SYSTEM_PROMPT


@dataclass(frozen=True)
class IntentResult:
    intent: Intent
    raw: dict[str, Any] | None
    parse_error: str | None = None


class IntentExtractor:
    def __init__(self, llm: ChatClient):
        self._llm = llm

    def extract(self, question: str) -> IntentResult:
        resp = self._llm.chat(
            [
                ChatMessage(role="system", content=INTENT_SYSTEM_PROMPT),
                ChatMessage(role="user", content=question),
            ]
        )
        content = resp["choices"][0]["message"].get("content") or ""
        try:
            obj = json.loads(content)
            return IntentResult(intent=Intent.from_json(obj), raw=obj, parse_error=None)
        except Exception as e:
            # Fallback to an unknown intent; agent can still proceed via catalog search.
            return IntentResult(
                intent=Intent(domain="other", task="unknown", metric="unknown", grain="unknown"),
                raw=None,
                parse_error=f"{type(e).__name__}: {e}",
            )

