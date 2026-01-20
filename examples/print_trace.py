from __future__ import annotations

# Allow running as a script without installing the package.
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from erp_agent_core import load_config
from erp_agent_core.agent.prompts import ANSWER_SYSTEM_PROMPT
from erp_agent_core.cache.memory_cache import MemoryCache
from erp_agent_core.db.mysql import MySQLDatabase
from erp_agent_core.embedding.mock_hash import MockHashEmbeddingClient
from erp_agent_core.llm.base import ChatMessage
from erp_agent_core.llm.fallback import FallbackChatClient
from erp_agent_core.llm.mock_rule import MockRuleChatClient
from erp_agent_core.llm.openai_compatible import OpenAICompatibleChatClient
from erp_agent_core.query_engine import QueryEngine, QueryRegistry, QuerySpec, register_table_queries
from erp_agent_core.tools.base import ToolContext
from erp_agent_core.tools.builtins.erp_query import ERPQueryTool
from erp_agent_core.tools.builtins.query_catalog import ERPQueryCatalogSearchTool
from erp_agent_core.tools.builtins.vector_search import VectorSearchTool
from erp_agent_core.tools.registry import ToolRegistry
from erp_agent_core.vectorstore.sqlite_store import SQLiteVectorStore
from erp_agent_core.agent.erp_agent import ErpAgent
from erp_agent_core.agent.erp_agent import _json_default


def main() -> int:
    cfg = load_config("examples/config/app.yml")

    db = MySQLDatabase(cfg.db)
    reg = QueryRegistry()

    def _register_offline_queries_from_schema_summary() -> None:
        # Fallback if MySQL isn't running: build a minimal query catalog from erp_schema_summary.json.
        summary_path = Path("erp_schema_summary.json")
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        tables = data.get("erp_tables") or []
        for t in tables:
            # Provide placeholder SQL so planner can choose query_id; erp.query will still error if DB is down.
            reg.register(
                QuerySpec(
                    query_id=f"{t}.list",
                    description=f"List rows from {t} (placeholder; requires DB).",
                    sql=f"SELECT * FROM `{t}` LIMIT %(limit)s OFFSET %(offset)s",
                    params_schema={
                        "type": "object",
                        "properties": {"tenant_id": {"type": "integer"}, "limit": {"type": "integer", "default": 10}, "offset": {"type": "integer", "default": 0}},
                        "required": [],
                        "additionalProperties": True,
                    },
                    cache_ttl_s=10,
                )
            )
            reg.register(
                QuerySpec(
                    query_id=f"{t}.get_by_id",
                    description=f"Get a row from {t} by id (placeholder; requires DB).",
                    sql=f"SELECT * FROM `{t}` WHERE `id`=%(id)s LIMIT 1",
                    params_schema={"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"], "additionalProperties": False},
                    cache_ttl_s=10,
                )
            )

    try:
        register_table_queries(db, reg, schema=cfg.db.database)
    except Exception as e:
        print("!! WARNING: MySQL is not reachable; running with offline query catalog only.")
        print("!! MySQL error:", type(e).__name__, str(e))
        _register_offline_queries_from_schema_summary()

    cache = MemoryCache(max_entries=cfg.cache.max_entries) if cfg.cache.enabled and cfg.cache.kind == "memory" else None
    engine = QueryEngine(db=db, registry=reg, cache=cache)

    # To keep this demo cheap/fast, use local mock embeddings (no network) and an empty vectorstore.
    embedder = MockHashEmbeddingClient(cfg.embedding.model_copy(update={"kind": "mock_hash"}))
    vs = SQLiteVectorStore("data/trace_vectorstore.sqlite3", namespace="trace")

    tools = ToolRegistry()
    class _SafeERPQueryTool(ERPQueryTool):
        def invoke(self, ctx: ToolContext, args: dict[str, Any]) -> Any:
            try:
                return super().invoke(ctx, args)
            except Exception as e:
                return {"error": {"type": type(e).__name__, "message": str(e)}}

    tools.register(_SafeERPQueryTool(engine))
    tools.register(ERPQueryCatalogSearchTool(reg))
    tools.register(VectorSearchTool(embedder=embedder, vectorstore=vs))

    planner_cfg = cfg.llm_planner or cfg.llm
    intent_cfg = cfg.llm_intent or planner_cfg
    # Keep the demo runnable if the remote OpenAI-compatible gateway is unavailable.
    mock_llm = MockRuleChatClient()
    planner = FallbackChatClient(OpenAICompatibleChatClient(planner_cfg), mock_llm)
    intent = FallbackChatClient(OpenAICompatibleChatClient(intent_cfg), mock_llm)
    answer = FallbackChatClient(OpenAICompatibleChatClient(cfg.llm), mock_llm)

    agent = ErpAgent(intent_llm=intent, planner_llm=planner, answer_llm=answer, tools=tools, max_steps=3)

    questions = [
        # Ambiguous metric -> clarify at intent stage
        "列出最近10条采购订单，并给出总金额（如果口径不明确请先问我按订单还是按入库）",
        # Non-ambiguous list -> should go through planner/tools
        "列出最近10条采购订单",
    ]

    for question in questions:
        out = agent.answer(question, ctx=ToolContext(user_id="u1", tenant_id=1))

        print("\n\n==============================")
        print("QUESTION:", question)
        print("==============================")

        print("=== INTENT MODEL OUTPUT (parsed) ===")
        print(json.dumps(out.intent, ensure_ascii=False, indent=2))

        print("\n=== PLANNER MODEL OUTPUTS (raw message content) ===")
        for i, s in enumerate(out.planner_steps or [], start=1):
            raw = s.get("raw") or {}
            content = (((raw.get("choices") or [{}])[0]).get("message") or {}).get("content")
            print(f"[step {i}] {content}")

        print("\n=== TOOL CALLS ===")
        for tc in out.tool_calls:
            print(tc["tool"], json.dumps(tc["args"], ensure_ascii=False, default=_json_default))
            r = tc["result"]
            if isinstance(r, dict) and "row_count" in r:
                print("  -> row_count:", r.get("row_count"), "meta:", r.get("meta"))
            elif isinstance(r, dict) and "hits" in r:
                print("  -> hits:", len(r.get("hits") or []))
            else:
                print("  ->", json.dumps(r, ensure_ascii=False, default=_json_default)[:400])

        print("\n=== ANSWER MODEL OUTPUT ===")
        if out.answer_raw is not None:
            content = (((out.answer_raw.get("choices") or [{}])[0]).get("message") or {}).get("content")
            print(content)
        else:
            payload = {"question": question, "intent": out.intent, "tool_calls": out.tool_calls}
            resp = answer.chat(
                [
                    ChatMessage(role="system", content=ANSWER_SYSTEM_PROMPT),
                    ChatMessage(role="user", content=json.dumps(payload, ensure_ascii=False, default=_json_default)),
                ]
            )
            content = (((resp.get("choices") or [{}])[0]).get("message") or {}).get("content")
            print(content)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
