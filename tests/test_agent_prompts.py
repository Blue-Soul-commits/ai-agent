import unittest

from erp_agent_core.agent.prompts import ANSWER_SYSTEM_PROMPT, PLANNER_SYSTEM_PROMPT
from erp_agent_core.agent.erp_agent import ErpAgent
from erp_agent_core.llm.base import ChatMessage
from erp_agent_core.tools.base import ToolContext
from erp_agent_core.tools.registry import ToolRegistry


class _StubLLM:
    def __init__(self, response_content: str):
        self._resp = response_content
        self.last_messages = None

    def chat(self, messages, **_kwargs):
        self.last_messages = messages
        return {"choices": [{"message": {"content": self._resp}}]}


class _StubTool:
    name = "vector.search"
    description = "stub"
    input_schema = {"type": "object", "properties": {}, "additionalProperties": True}

    def invoke(self, ctx, args):  # noqa: ARG002
        return {"hits": []}


class TestAgentPrompts(unittest.TestCase):
    def test_planner_prompt_is_used(self):
        intent = _StubLLM('{"domain":"other","task":"unknown","entities":{},"time_range":{"from":null,"to":null},"metric":"unknown","grain":"unknown","filters":{},"ambiguities":[],"clarify_question":null}')
        planner = _StubLLM('{"action":"final","final_answer":"ok"}')
        answer = _StubLLM("should_not_be_used")
        tools = ToolRegistry()
        tools.register(_StubTool())

        agent = ErpAgent(intent_llm=intent, planner_llm=planner, answer_llm=answer, tools=tools)
        out = agent.answer("hi", ctx=ToolContext())
        self.assertEqual(out.text, "ok")
        self.assertIsNotNone(planner.last_messages)
        self.assertEqual(planner.last_messages[0].role, "system")
        self.assertEqual(planner.last_messages[0].content, PLANNER_SYSTEM_PROMPT)

    def test_answer_prompt_is_used(self):
        # Iterative planner: first call a tool, then finalize.
        class _SeqPlanner:
            def __init__(self):
                self.i = 0
                self.last_messages = None

            def chat(self, messages, **_kwargs):
                self.last_messages = messages
                self.i += 1
                if self.i == 1:
                    return {"choices": [{"message": {"content": '{"action":"tool","tool":"vector.search","args":{"query":"x"},"why":"y"}'}}]}
                return {"choices": [{"message": {"content": '{"action":"final","final_answer":"done"}'}}]}

        intent = _StubLLM('{"domain":"other","task":"unknown","entities":{},"time_range":{"from":null,"to":null},"metric":"unknown","grain":"unknown","filters":{},"ambiguities":[],"clarify_question":null}')
        planner = _SeqPlanner()
        answer = _StubLLM("final")
        tools = ToolRegistry()
        tools.register(_StubTool())

        agent = ErpAgent(intent_llm=intent, planner_llm=planner, answer_llm=answer, tools=tools)
        out = agent.answer("hi", ctx=ToolContext())
        self.assertEqual(out.text, "done")
        # Ensure answer model is not invoked when planner finalizes.
        self.assertIsNone(answer.last_messages)


class _FinalAfterToolsPlanner:
    def __init__(self):
        self.i = 0
        self.last_messages = None

    def chat(self, messages, **_kwargs):
        self.last_messages = messages
        self.i += 1
        if self.i == 1:
            return {"choices": [{"message": {"content": '{"action":"tool","tool":"vector.search","args":{"query":"x"},"why":"y"}'}}]}
        if self.i == 2:
            return {"choices": [{"message": {"content": '{"action":"tool","tool":"vector.search","args":{"query":"x2"},"why":"y2"}'}}]}
        return {"choices": [{"message": {"content": '{"action":"tool","tool":"vector.search","args":{"query":"x3"},"why":"y3"}'}}]}


class TestAnswerModel(unittest.TestCase):
    def test_answer_prompt_is_used_when_steps_exhausted(self):
        intent = _StubLLM('{"domain":"other","task":"unknown","entities":{},"time_range":{"from":null,"to":null},"metric":"unknown","grain":"unknown","filters":{},"ambiguities":[],"clarify_question":null}')
        planner = _FinalAfterToolsPlanner()
        answer = _StubLLM("final")
        tools = ToolRegistry()
        tools.register(_StubTool())

        agent = ErpAgent(intent_llm=intent, planner_llm=planner, answer_llm=answer, tools=tools, max_steps=2)
        out = agent.answer("hi", ctx=ToolContext())
        self.assertEqual(out.text, "final")
        self.assertEqual(answer.last_messages[0].role, "system")
        self.assertEqual(answer.last_messages[0].content, ANSWER_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
