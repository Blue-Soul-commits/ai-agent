from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from pydantic import BaseModel, ValidationError

from ..cache.base import Cache
from ..db.mysql import MySQLDatabase
from .registry import QueryRegistry, QuerySpec


class _ParamsWrapper(BaseModel):
    # free-form; we validate per QuerySpec schema separately (via pydantic's JSON schema not directly).
    params: dict[str, Any]


def _cache_key(query_id: str, params: dict[str, Any], *, tenant_id: int) -> str:
    norm = json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    raw = f"{tenant_id}:{query_id}:{norm}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class QueryEngine:
    def __init__(self, *, db: MySQLDatabase, registry: QueryRegistry, cache: Cache | None = None):
        self._db = db
        self._reg = registry
        self._cache = cache

    def execute(self, *, query_id: str, params: dict[str, Any], tenant_id: int = 1, bypass_cache: bool = False) -> dict[str, Any]:
        spec = self._reg.get(query_id)

        # Basic safety: must be SELECT-only.
        sql = spec.sql.strip()
        if not sql.lower().startswith("select"):
            raise ValueError("QuerySpec must be SELECT-only")

        # Validate params shape (lightweight: ensure dict).
        try:
            _ParamsWrapper(params=params)
        except ValidationError as e:
            raise ValueError(f"Invalid params for {query_id}: {e}") from e

        # Cache
        ck = _cache_key(query_id, params, tenant_id=tenant_id)
        ttl = spec.cache_ttl_s
        if self._cache and ttl and not bypass_cache:
            hit = self._cache.get(ck)
            if hit is not None:
                hit["meta"]["cache_hit"] = True
                return hit

        # Execute
        t0 = time.time()
        # Drop params not declared in schema (prevents accidental injection and avoids driver formatting errors).
        sql_params = self._render_params(spec, params, tenant_id=tenant_id)
        rows = self._db.query(sql, sql_params)
        cost_ms = int((time.time() - t0) * 1000)

        out = {"rows": rows, "row_count": len(rows), "meta": {"query_id": query_id, "cost_ms": cost_ms, "cache_hit": False}}
        if self._cache and ttl:
            self._cache.set(ck, out, ttl_s=ttl)
        return out

    def _render_params(self, spec: QuerySpec, params: dict[str, Any], *, tenant_id: int) -> dict[str, Any]:
        """Prepare a mapping for named-parameter SQL (PyMySQL %(name)s)."""
        schema_props = (spec.params_schema or {}).get("properties", {})
        required = set((spec.params_schema or {}).get("required", []))
        out = dict(params)

        # Inject tenant_id by default if query supports it.
        if "tenant_id" in schema_props and "tenant_id" not in out:
            out["tenant_id"] = tenant_id

        # Fill defaults from schema.
        for k, spec_ in schema_props.items():
            if k not in out and isinstance(spec_, dict) and "default" in spec_:
                out[k] = spec_["default"]

        # Keep only keys declared in schema to avoid MySQL driver formatting issues.
        allowed = set(schema_props.keys())
        if allowed:
            out = {k: v for k, v in out.items() if k in allowed}

        # Ensure required are present.
        missing = [k for k in required if k not in out]
        if missing:
            raise ValueError(f"Missing required params for {spec.query_id}: {', '.join(missing)}")
        return out
