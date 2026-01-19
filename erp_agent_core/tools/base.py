from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolContext:
    """Execution context passed into tools.

    Keep this small and serializable; HTTP wrapper can populate later.
    """

    user_id: str = "anonymous"
    tenant_id: int = 1
    trace_id: str | None = None


class Tool(Protocol):
    name: str
    description: str
    input_schema: dict[str, Any]  # JSON schema for tool arguments

    def invoke(self, ctx: ToolContext, args: dict[str, Any]) -> Any:
        raise NotImplementedError

