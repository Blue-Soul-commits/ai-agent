from __future__ import annotations

from typing import Any

from ..db.mysql import MySQLDatabase
from .registry import QueryRegistry, QuerySpec


def _has(cols: set[str], name: str) -> bool:
    return name in cols


def register_table_queries(db: MySQLDatabase, registry: QueryRegistry, *, schema: str, table_prefix: str = "erp_") -> None:
    """Register generic get/list/stats queries for all tables matching prefix.

    Queries are conservative:
    - get_by_id: by id (+ tenant_id if column exists)
    - list: supports optional filters on common columns + pagination
    - stats: count + status distribution if status exists
    """
    # NOTE: information_schema uses uppercase column names (TABLE_NAME/COLUMN_NAME).
    # Some MySQL drivers preserve the original casing for dict keys even if you write `table_name` in SQL.
    # Use explicit aliases to ensure stable keys across environments.
    tables = db.query(
        "SELECT TABLE_NAME AS table_name FROM information_schema.tables WHERE table_schema=%s AND TABLE_NAME LIKE %s",
        (schema, f"{table_prefix}%"),
    )
    for row in tables:
        table = row["table_name"]
        cols_rows = db.query(
            "SELECT COLUMN_NAME AS column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
            (schema, table),
        )
        cols = {r["column_name"] for r in cols_rows}
        _register_one(table, cols, registry)


def _register_one(table: str, cols: set[str], registry: QueryRegistry) -> None:
    # 1) get_by_id
    if _has(cols, "id"):
        wh = ["`id`=%(id)s"]
        if _has(cols, "tenant_id"):
            wh.append("`tenant_id`=%(tenant_id)s")
        sql = f"SELECT * FROM `{table}` WHERE " + " AND ".join(wh) + " LIMIT 1"
        registry.register(
            QuerySpec(
                query_id=f"{table}.get_by_id",
                description=f"Get a row from {table} by primary id.",
                sql=sql,
                params_schema={
                    "type": "object",
                    "properties": {"id": {"type": "integer"}, "tenant_id": {"type": "integer"}},
                    "required": ["id"] + (["tenant_id"] if _has(cols, "tenant_id") else []),
                    "additionalProperties": False,
                },
                cache_ttl_s=10,
            )
        )

    # 2) list
    filters: list[tuple[str, str]] = []
    if _has(cols, "no"):
        # NOTE: PyMySQL uses printf-style formatting for placeholders; literal '%' must be escaped as '%%'.
        filters.append(("no", "`no` LIKE CONCAT('%%', %(no)s, '%%')"))
    if _has(cols, "name"):
        filters.append(("name", "`name` LIKE CONCAT('%%', %(name)s, '%%')"))
    if _has(cols, "status"):
        filters.append(("status", "`status`=%(status)s"))
    if _has(cols, "create_time"):
        filters.append(("create_time_from", "`create_time`>=%(create_time_from)s"))
        filters.append(("create_time_to", "`create_time`<%(create_time_to)s"))
    if _has(cols, "update_time"):
        filters.append(("update_time_from", "`update_time`>=%(update_time_from)s"))
        filters.append(("update_time_to", "`update_time`<%(update_time_to)s"))
    if _has(cols, "deleted"):
        filters.append(("deleted", "`deleted`=%(deleted)s"))

    wh = []
    props: dict[str, Any] = {}
    required: list[str] = []

    if _has(cols, "tenant_id"):
        wh.append("`tenant_id`=%(tenant_id)s")
        props["tenant_id"] = {"type": "integer"}
        required.append("tenant_id")

    for key, clause in filters:
        wh.append(f"(%({key})s IS NULL OR {clause})")
        props[key] = {"type": ["null", "string" if "LIKE" in clause else "integer"], "default": None}

    # Pagination
    props["limit"] = {"type": "integer", "minimum": 1, "maximum": 2000, "default": 200}
    props["offset"] = {"type": "integer", "minimum": 0, "default": 0}

    # Query uses "param is null OR ..." pattern, so we pass all filter params in order.
    sql = f"SELECT * FROM `{table}`"
    if wh:
        sql += " WHERE " + " AND ".join(wh)

    # Prefer a time-like column for "recent/latest" semantics; fallback to id.
    # This improves accuracy for questions like "最近10条采购订单" without needing DB changes.
    order_candidates = [
        "order_time",
        "bill_time",
        "biz_time",
        "arrival_time",
        "create_time",
        "update_time",
        "id",
    ]
    order_col = next((c for c in order_candidates if _has(cols, c)), None)
    if order_col:
        # Stable ordering with id tie-breaker when possible.
        if order_col != "id" and _has(cols, "id"):
            sql += f" ORDER BY `{order_col}` DESC, `id` DESC"
        else:
            sql += f" ORDER BY `{order_col}` DESC"
    elif _has(cols, "id"):
        sql += " ORDER BY `id` DESC"

    sql += " LIMIT %(limit)s OFFSET %(offset)s"

    registry.register(
        QuerySpec(
            query_id=f"{table}.list",
            description=f"List rows from {table} with optional filters and pagination.",
            sql=sql,
            params_schema={
                "type": "object",
                "properties": props,
                "required": required,
                "additionalProperties": False,
            },
            cache_ttl_s=10,
        )
    )

    # 3) stats
    if _has(cols, "status"):
        wh = []
        props = {}
        required = []
        if _has(cols, "tenant_id"):
            wh.append("`tenant_id`=%(tenant_id)s")
            props["tenant_id"] = {"type": "integer"}
            required.append("tenant_id")
        sql = f"SELECT `status`, COUNT(*) AS `count` FROM `{table}`"
        if wh:
            sql += " WHERE " + " AND ".join(wh)
        sql += " GROUP BY `status` ORDER BY `count` DESC"
        registry.register(
            QuerySpec(
                query_id=f"{table}.status_stats",
                description=f"Count distribution by status for {table}.",
                sql=sql,
                params_schema={
                    "type": "object",
                    "properties": props,
                    "required": required,
                    "additionalProperties": False,
                },
                cache_ttl_s=30,
            )
        )
