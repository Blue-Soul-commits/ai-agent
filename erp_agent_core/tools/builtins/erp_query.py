from __future__ import annotations

from typing import Any

from ...query_engine.engine import QueryEngine
from ..base import Tool, ToolContext


class ERPQueryTool(Tool):
    name = "erp.query"
    description = "Execute a registered ERP query template (query_id + params)."
    input_schema = {
        "type": "object",
        "properties": {
            "query_id": {"type": "string"},
            "params": {"type": "object"},
            "parameters": {"type": "object", "description": "alias of params"},
            "bypass_cache": {"type": "boolean", "default": False},
        },
        "required": ["query_id"],
        "additionalProperties": False,
    }

    def __init__(self, engine: QueryEngine):
        self._engine = engine

    def invoke(self, ctx: ToolContext, args: dict[str, Any]) -> Any:
        qid = str(args["query_id"])
        params = args.get("params")
        if params is None:
            params = args.get("parameters")
        # Some planners mistakenly put query params at the top-level of args (e.g. {"query_id": "...", "limit": 10}).
        # Be tolerant: if params is absent, treat all extra keys as params.
        if params is None:
            extras = {k: v for k, v in args.items() if k not in ("query_id", "params", "parameters", "bypass_cache")}
            if extras:
                params = extras
        params = dict(params or {})

        # Normalize common planner-produced pagination keys to the engine's convention.
        # (QuerySpec uses limit/offset; planners often output page/page_size.)
        if "limit" not in params and "page_size" in params:
            try:
                params["limit"] = int(params["page_size"])
            except Exception:
                pass
        if "limit" not in params and "per_page" in params:
            try:
                params["limit"] = int(params["per_page"])
            except Exception:
                pass
        if "offset" not in params and "page" in params and ("page_size" in params or "per_page" in params or "limit" in params):
            try:
                page = int(params.get("page", 1))
                page_size = int(params.get("page_size") or params.get("per_page") or params.get("limit") or 0)
                if page >= 1 and page_size > 0:
                    params["offset"] = (page - 1) * page_size
            except Exception:
                pass

        bypass = bool(args.get("bypass_cache", False))
        return self._engine.execute(query_id=qid, params=params, tenant_id=ctx.tenant_id, bypass_cache=bypass)
