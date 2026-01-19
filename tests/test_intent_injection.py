import json
import unittest

from erp_agent_core.agent.erp_agent import ErpAgent
from erp_agent_core.tools.base import ToolContext
from erp_agent_core.tools.registry import ToolRegistry


class _CapturePlanner:
    def __init__(self):
        self.payloads = []

    def chat(self, messages, **_kwargs):
        # User message is JSON payload
        payload = json.loads(messages[1].content)
        self.payloads.append(payload)
        return {"choices": [{"message": {"content": '{"action":"final","final_answer":"ok"}'}}]}


class _StubLLM:
    def __init__(self, content: str):
        self.content = content

    def chat(self, messages, **_kwargs):  # noqa: ARG002
        return {"choices": [{"message": {"content": self.content}}]}


class _NoopTool:
    name = "vector.search"
    description = "noop"
    input_schema = {"type": "object", "properties": {}, "additionalProperties": True}

    def invoke(self, ctx, args):  # noqa: ARG002
        return {"hits": []}


class TestIntentInjection(unittest.TestCase):
    def test_intent_is_injected_into_planner_payload(self):
        intent = _StubLLM(
            '{"domain":"purchase","task":"list","entities":{"supplier":{"name_or_no":"S","id":null}},'
            '"time_range":{"from":"2026-01-01","to":"2026-01-31"},"metric":"amount","grain":"supplier","filters":{},'
            '"ambiguities":[],"clarify_question":null}'
        )
        planner = _CapturePlanner()
        answer = _StubLLM("unused")

        tools = ToolRegistry()
        tools.register(_NoopTool())

        agent = ErpAgent(intent_llm=intent, planner_llm=planner, answer_llm=answer, tools=tools)
        out = agent.answer("xx", ctx=ToolContext())
        self.assertEqual(out.text, "ok")
        self.assertTrue(planner.payloads)
        self.assertEqual(planner.payloads[0]["intent"]["domain"], "purchase")


if __name__ == "__main__":
    unittest.main()

