from __future__ import annotations

# Allow running as a script without installing the package.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from erp_agent_core import load_config
from erp_agent_core.agent.erp_agent import ErpAgent
from erp_agent_core.cache.memory_cache import MemoryCache
from erp_agent_core.cache.sqlite_cache import SQLiteCache
from erp_agent_core.db.mysql import MySQLDatabase
from erp_agent_core.embedding.mock_hash import MockHashEmbeddingClient
from erp_agent_core.embedding.openai_compatible import OpenAICompatibleEmbeddingClient
from erp_agent_core.indexing.indexer import ERPIndexer
from erp_agent_core.llm.fallback import FallbackChatClient
from erp_agent_core.llm.mock_rule import MockRuleChatClient
from erp_agent_core.llm.openai_compatible import OpenAICompatibleChatClient
from erp_agent_core.query_engine import QueryEngine, QueryRegistry, register_table_queries
from erp_agent_core.tools.base import ToolContext
from erp_agent_core.tools.builtins.query_catalog import ERPQueryCatalogSearchTool
from erp_agent_core.tools.builtins.erp_query import ERPQueryTool
from erp_agent_core.tools.builtins.vector_search import VectorSearchTool
from erp_agent_core.tools.registry import ToolRegistry
from erp_agent_core.vectorstore.sqlite_store import SQLiteVectorStore


def main() -> int:
    cfg = load_config("examples/config/app.yml")

    db = MySQLDatabase(cfg.db)

    # Query registry + engine
    reg = QueryRegistry()
    register_table_queries(db, reg, schema=cfg.db.database)
    if cfg.cache.enabled and cfg.cache.kind == "memory":
        cache = MemoryCache(max_entries=cfg.cache.max_entries)
    elif cfg.cache.enabled and cfg.cache.kind == "sqlite":
        cache = SQLiteCache(cfg.cache.sqlite_path)
    else:
        cache = None
    engine = QueryEngine(db=db, registry=reg, cache=cache)

    # Vector store indexing (schema + query specs)
    vs = SQLiteVectorStore(cfg.vectorstore.path, namespace=cfg.vectorstore.namespace)
    if cfg.embedding.kind == "mock_hash":
        embedder = MockHashEmbeddingClient(cfg.embedding)
    else:
        embedder = OpenAICompatibleEmbeddingClient(cfg.embedding)
    indexer = ERPIndexer(db=db, embedder=embedder, vectorstore=vs, schema=cfg.db.database, query_registry=reg)
    try:
        indexer.index_schema()
    except Exception as e:
        # Some OpenAI-compatible gateways don't support embeddings (or restrict models), which would break the demo.
        # Fall back to local deterministic embeddings so the rest of the agent demo can run end-to-end.
        print("!! WARNING: embedding/indexing failed; falling back to mock_hash embeddings for demo.")
        print("!! embedding error:", type(e).__name__, str(e))
        embedder = MockHashEmbeddingClient(cfg.embedding.model_copy(update={"kind": "mock_hash", "dims": cfg.embedding.dims or 256}))
        indexer = ERPIndexer(db=db, embedder=embedder, vectorstore=vs, schema=cfg.db.database, query_registry=reg)
        indexer.index_schema()

    tools = ToolRegistry()
    tools.register(ERPQueryTool(engine))
    tools.register(ERPQueryCatalogSearchTool(reg))
    tools.register(VectorSearchTool(embedder=embedder, vectorstore=vs))

    planner_cfg = cfg.llm_planner or cfg.llm
    intent_cfg = cfg.llm_intent or planner_cfg
    mock_llm = MockRuleChatClient()
    planner = FallbackChatClient(OpenAICompatibleChatClient(planner_cfg), mock_llm)
    intent = FallbackChatClient(OpenAICompatibleChatClient(intent_cfg), mock_llm)
    answer = FallbackChatClient(OpenAICompatibleChatClient(cfg.llm), mock_llm)

    agent = ErpAgent(intent_llm=intent, planner_llm=planner, answer_llm=answer, tools=tools)

    q = "帮我列出最近10条采购订单"
    out = agent.answer(q, ctx=ToolContext(user_id="u1", tenant_id=1))
    print("=== INTENT ===")
    print(out.intent)
    print("=== PLANNER STEPS ===")
    for s in out.planner_steps or []:
        print(s["step"])
    print("=== TOOL CALLS ===")
    for tc in out.tool_calls:
        print(tc["tool"], tc["args"])
    print("=== ANSWER ===")
    print(out.text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
