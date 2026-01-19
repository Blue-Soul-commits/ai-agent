from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ..llm.base import ChatClient, ChatMessage
from ..tools.base import ToolContext
from ..tools.registry import ToolRegistry
from .intent_extractor import IntentExtractor, IntentResult
from .prompts import ANSWER_SYSTEM_PROMPT, PLANNER_SYSTEM_PROMPT


def _json_default(o: Any) -> Any:
    try:
        import datetime as _dt

        if isinstance(o, (_dt.datetime, _dt.date)):
            return o.isoformat()
    except Exception:
        pass
    try:
        from decimal import Decimal

        if isinstance(o, Decimal):
            return float(o)
    except Exception:
        pass
    if isinstance(o, (bytes, bytearray, memoryview)):
        return None
    return str(o)


@dataclass(frozen=True)
class AgentAnswer:
    text: str
    tool_calls: list[dict[str, Any]]
    plan: dict[str, Any] | None
    # Debug: raw outputs
    intent: dict[str, Any] | None = None
    planner_steps: list[dict[str, Any]] | None = None
    answer_raw: dict[str, Any] | None = None


class ErpAgent:
    """Minimal agentic RAG loop:
    - planner model outputs JSON plan with tool calls
    - execute tools
    - answer model summarizes based on tool outputs
    """

    def __init__(
        self,
        *,
        intent_llm: ChatClient,
        planner_llm: ChatClient,
        answer_llm: ChatClient,
        tools: ToolRegistry,
        max_steps: int = 6,
    ):
        self._intent = IntentExtractor(intent_llm)
        self._planner = planner_llm
        self._answer = answer_llm
        self._tools = tools
        self._max_steps = max_steps

    def answer(self, question: str, *, ctx: ToolContext) -> AgentAnswer:
        intent_res = self._intent.extract(question)
        if intent_res.intent.needs_clarify():
            cq = intent_res.intent.clarify_question or "你的问题存在口径/对象歧义，请补充更具体的条件。"
            return AgentAnswer(
                text=cq,
                tool_calls=[],
                plan={"trace": []},
                intent=intent_res.raw,
                planner_steps=[],
                answer_raw=None,
            )

        tool_calls: list[dict[str, Any]] = []
        trace: list[dict[str, Any]] = []
        planner_steps: list[dict[str, Any]] = []

        for _ in range(self._max_steps):
            step, raw = self._next_step(question, intent_res, tool_calls)
            trace.append(step)
            planner_steps.append({"step": step, "raw": raw})

            action = step.get("action")
            if action == "clarify":
                return AgentAnswer(
                    text=str(step.get("clarify_question") or ""),
                    tool_calls=tool_calls,
                    plan={"trace": trace},
                    intent=intent_res.raw,
                    planner_steps=planner_steps,
                    answer_raw=None,
                )
            if action == "final":
                return AgentAnswer(
                    text=str(step.get("final_answer") or ""),
                    tool_calls=tool_calls,
                    plan={"trace": trace},
                    intent=intent_res.raw,
                    planner_steps=planner_steps,
                    answer_raw=None,
                )
            if action != "tool":
                return AgentAnswer(
                    text="规划输出不合法（action 不是 tool/clarify/final），请重述问题。",
                    tool_calls=tool_calls,
                    plan={"trace": trace},
                    intent=intent_res.raw,
                    planner_steps=planner_steps,
                    answer_raw=None,
                )

            tool = step.get("tool")
            args = step.get("args") or {}
            try:
                result = self._tools.call(tool, ctx=ctx, args=args)
            except Exception as e:
                result = {"error": {"type": type(e).__name__, "message": str(e)}}
            tool_calls.append({"tool": tool, "args": args, "result": result})

        # Max steps reached: produce best-effort answer.
        answer_text, answer_raw = self._make_answer(question, intent_res, tool_calls)
        return AgentAnswer(
            text=answer_text,
            tool_calls=tool_calls,
            plan={"trace": trace},
            intent=intent_res.raw,
            planner_steps=planner_steps,
            answer_raw=answer_raw,
        )

    def _next_step(self, question: str, intent_res: IntentResult, tool_calls: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
        payload = {"question": question, "intent": intent_res.raw, "tool_calls": tool_calls}
        resp = self._planner.chat(
            [
                ChatMessage(role="system", content=PLANNER_SYSTEM_PROMPT),
                ChatMessage(role="user", content=json.dumps(payload, ensure_ascii=False, default=_json_default)),
            ]
        )
        content = resp["choices"][0]["message"].get("content") or ""
        try:
            step = json.loads(content)
            step = self._normalize_step(step)
            return step, resp
        except Exception as e:
            return {"action": "clarify", "clarify_question": f"规划输出不是JSON，无法执行。请重述需求（错误：{type(e).__name__}）"}, resp

    @staticmethod
    def _normalize_step(step: dict[str, Any]) -> dict[str, Any]:
        """Coerce slightly-off planner outputs into the expected schema."""
        action = step.get("action")
        if action in ("tool", "clarify", "final"):
            return step
        # If a tool name is present, treat it as a tool action.
        if isinstance(step.get("tool"), str) and step.get("tool"):
            step["action"] = "tool"
            return step
        if step.get("clarify_question"):
            step["action"] = "clarify"
            return step
        if step.get("final_answer"):
            step["action"] = "final"
            return step
        # Default to clarify.
        step["action"] = "clarify"
        step.setdefault("clarify_question", "需要补充信息才能继续，请更具体描述。")
        return step

    def _make_answer(self, question: str, intent_res: IntentResult, tool_calls: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        payload = {"question": question, "intent": intent_res.raw, "tool_calls": tool_calls}
        resp = self._answer.chat(
            [
                ChatMessage(role="system", content=ANSWER_SYSTEM_PROMPT),
                ChatMessage(role="user", content=json.dumps(payload, ensure_ascii=False, default=_json_default)),
            ]
        )
        return resp["choices"][0]["message"].get("content") or "", resp
