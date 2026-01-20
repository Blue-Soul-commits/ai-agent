from __future__ import annotations

import json
from typing import Any

from .base import ChatClient, ChatMessage


def _mk_resp(content: str) -> dict[str, Any]:
    # Return an OpenAI-compatible chat.completions-like payload.
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


class MockRuleChatClient(ChatClient):
    """Local, no-network, rule-based chat client for demos.

    This is not "smart"; it only aims to keep examples runnable when the remote
    OpenAI-compatible gateway is unavailable (e.g., 401/timeout).
    """

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        system = ""
        user = ""
        for m in messages:
            if m.role == "system":
                system = str(m.content or "")
            if m.role == "user":
                user = str(m.content or "")

        # Try to parse the common agent payload envelope.
        payload: dict[str, Any] | None = None
        try:
            payload = json.loads(user)
        except Exception:
            payload = None

        if "意图解析模型" in system or "INTENT" in system.upper():
            return _mk_resp(self._intent(user if payload is None else str(payload.get("question") or "")))
        if "规划模型" in system or "思考模型" in system:
            return _mk_resp(self._planner(payload or {}))
        if "回答模型" in system:
            return _mk_resp(self._answer(payload or {}))

        # Generic fallback
        return _mk_resp("mock: ok")

    def _intent(self, question: str) -> str:
        q = question or ""
        intent: dict[str, Any] = {
            "domain": "other",
            "task": "unknown",
            "entities": {
                "customer": {"name_or_no": None, "id": None},
                "supplier": {"name_or_no": None, "id": None},
                "product": {"name_or_no": None, "id": None},
                "warehouse": {"name_or_no": None, "id": None},
                "document_no": None,
            },
            "time_range": {"from": None, "to": None},
            "metric": "unknown",
            "grain": "none",
            "filters": {"status": None},
            "ambiguities": [],
            "clarify_question": None,
        }

        if "采购订单" in q or "采购" in q:
            intent["domain"] = "purchase"
            if "列出" in q or "最近" in q or "列表" in q:
                intent["task"] = "list"
            if "金额" in q or "总额" in q:
                intent["metric"] = "amount"
            if "总金额" in q and ("按订单" in q or "按入库" in q):
                # user already hints clarify; keep ambiguity.
                intent["ambiguities"] = ["采购金额口径不明确，可能是订单金额或入库金额"]
                intent["clarify_question"] = "请问您需要的采购金额是按采购订单金额统计，还是按入库金额统计？"

        return json.dumps(intent, ensure_ascii=False)

    def _planner(self, payload: dict[str, Any]) -> str:
        question = str(payload.get("question") or "")
        tool_calls = payload.get("tool_calls") or []

        # Step 1: find query ids.
        if not tool_calls:
            return json.dumps(
                {
                    "action": "tool",
                    "tool": "erp.query_catalog.search",
                    "args": {"query": question, "limit": 5},
                    "why": "先在查询目录中找到合适的 query_id。",
                    "clarify_question": None,
                },
                ensure_ascii=False,
            )

        last = tool_calls[-1]
        if last.get("tool") == "erp.query_catalog.search":
            hits = ((last.get("result") or {}).get("hits") or [])
            qid = None
            for h in hits:
                if isinstance(h, dict) and str(h.get("query_id") or "").endswith(".list"):
                    qid = h.get("query_id")
                    break
            qid = qid or (hits[0].get("query_id") if hits and isinstance(hits[0], dict) else None)
            if not qid:
                return json.dumps(
                    {"action": "clarify", "clarify_question": "找不到可用的 query_id，请换个说法（例如包含具体单据类型）。", "why": "无可用查询。"},
                    ensure_ascii=False,
                )
            return json.dumps(
                {
                    "action": "tool",
                    "tool": "erp.query",
                    "args": {"query_id": qid, "params": {"limit": 10, "offset": 0}},
                    "why": "执行列表查询获取最近的记录（默认按模板的 ORDER BY）。",
                    "clarify_question": None,
                },
                ensure_ascii=False,
            )

        if last.get("tool") == "erp.query":
            return json.dumps(
                {"action": "final", "final_answer": "已查询到结果，下面将基于工具输出给出整理后的回答。"},
                ensure_ascii=False,
            )

        return json.dumps(
            {"action": "final", "final_answer": "已完成工具调用。"},
            ensure_ascii=False,
        )

    def _answer(self, payload: dict[str, Any]) -> str:
        tool_calls = payload.get("tool_calls") or []
        rows: list[dict[str, Any]] = []
        qid = None
        for tc in tool_calls:
            if tc.get("tool") == "erp.query":
                res = tc.get("result") or {}
                qid = (res.get("meta") or {}).get("query_id") or tc.get("args", {}).get("query_id")
                rows = res.get("rows") or []

        if not rows:
            return "当前没有可用的查询结果（可能是没有调用 erp.query，或查询返回空）。"

        # Heuristic fields for common docs.
        lines = []
        lines.append(f"使用 query_id: {qid}")
        lines.append(f"返回 {len(rows)} 条记录（展示前 10 条）：")
        show = rows[:10]
        for i, r in enumerate(show, start=1):
            no = r.get("no") or r.get("order_no") or r.get("bill_no") or r.get("id")
            status = r.get("status")
            t = r.get("order_time") or r.get("create_time") or r.get("update_time")
            lines.append(f"{i}. no={no} status={status} time={t}")
        return "\n".join(lines)
