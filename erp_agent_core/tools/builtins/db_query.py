from __future__ import annotations

from typing import Any

from ...db.mysql import MySQLDatabase
from ..base import Tool, ToolContext


class DBQueryTool(Tool):
    name = "db.query"
    description = "Run a read-only SQL query (library-level; HTTP layer should add auth/audit)."
    input_schema = {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "SELECT-only SQL"},
            "params": {"type": "array", "items": {}, "description": "Positional params for the query"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 5000, "default": 1000},
        },
        "required": ["sql"],
        "additionalProperties": False,
    }

    def __init__(self, db: MySQLDatabase):
        self._db = db

    def invoke(self, ctx: ToolContext, args: dict[str, Any]) -> Any:
        sql = str(args["sql"]).strip()
        if not sql.lower().startswith("select"):
            raise ValueError("Only SELECT is allowed")
        limit = int(args.get("limit", 1000))
        # Defensive: enforce a hard limit even if user forgets.
        if "limit" not in sql.lower():
            sql = f"{sql} LIMIT {limit}"
        params = args.get("params") or []
        rows = self._db.query(sql, tuple(params))
        return {"rows": rows, "row_count": len(rows)}

