from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class QuerySpec:
    query_id: str
    description: str
    sql: str
    params_schema: dict[str, Any]
    cache_ttl_s: int | None = None


class QueryRegistry:
    def __init__(self):
        self._q: dict[str, QuerySpec] = {}

    def register(self, spec: QuerySpec) -> None:
        if spec.query_id in self._q:
            raise ValueError(f"QuerySpec already registered: {spec.query_id}")
        self._q[spec.query_id] = spec

    def get(self, query_id: str) -> QuerySpec:
        if query_id not in self._q:
            raise KeyError(f"Unknown query_id: {query_id}")
        return self._q[query_id]

    def list(self) -> list[QuerySpec]:
        return list(self._q.values())

    def to_vector_docs(self) -> list[dict[str, Any]]:
        docs = []
        for spec in self._q.values():
            docs.append(
                {
                    "doc_id": f"query:{spec.query_id}",
                    "type": "query_spec",
                    "text": f"{spec.query_id}\n{spec.description}\nSQL:\n{spec.sql}\nPARAMS:\n{json.dumps(spec.params_schema, ensure_ascii=False)}",
                    "metadata": {"query_id": spec.query_id, "kind": "query_spec"},
                }
            )
        return docs
