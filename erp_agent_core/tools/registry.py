from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .base import Tool, ToolContext


@dataclass(frozen=True)
class RegisteredTool:
    tool: Tool

    def as_openai_tool(self) -> dict[str, Any]:
        # OpenAI tool schema: {type:"function", function:{name,description,parameters}}
        return {
            "type": "function",
            "function": {
                "name": self.tool.name,
                "description": self.tool.description,
                "parameters": self.tool.input_schema,
            },
        }


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = RegisteredTool(tool=tool)

    def get(self, name: str) -> RegisteredTool:
        if name not in self._tools:
            raise KeyError(f"Unknown tool: {name}")
        return self._tools[name]

    def list(self) -> list[RegisteredTool]:
        return list(self._tools.values())

    def as_openai_tools(self) -> list[dict[str, Any]]:
        return [t.as_openai_tool() for t in self.list()]

    def call(self, name: str, *, ctx: ToolContext, args: dict[str, Any]) -> Any:
        return self.get(name).tool.invoke(ctx, args)

