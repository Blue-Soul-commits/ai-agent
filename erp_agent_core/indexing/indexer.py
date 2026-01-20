from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ..db.mysql import MySQLDatabase
from ..embedding.base import EmbeddingClient
from ..query_engine.registry import QueryRegistry
from ..vectorstore.base import VectorStore


@dataclass(frozen=True)
class IndexStats:
    docs_upserted: int


class ERPIndexer:
    """Build vector docs from ERP schema, query specs, and optionally row data."""

    def __init__(
        self,
        *,
        db: MySQLDatabase,
        embedder: EmbeddingClient,
        vectorstore: VectorStore,
        schema: str,
        query_registry: QueryRegistry | None = None,
    ):
        self._db = db
        self._embedder = embedder
        self._vs = vectorstore
        self._schema = schema
        self._qr = query_registry

    def index_schema(self) -> IndexStats:
        # NOTE: PyMySQL uses printf-style formatting; avoid literal '%' in SQL strings.
        cols = self._db.query(
            """
            SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name, DATA_TYPE AS data_type, COLUMN_TYPE AS column_type
            FROM information_schema.columns
            WHERE table_schema=%s AND table_name LIKE %s
            ORDER BY table_name, ordinal_position
            """,
            (self._schema, r"erp\_%"),
        )
        by_table: dict[str, list[dict[str, Any]]] = {}
        for r in cols:
            by_table.setdefault(r["table_name"], []).append(r)

        docs = []
        for table, rows in by_table.items():
            lines = [f"{table} columns:"]
            for c in rows:
                lines.append(f"- {c['column_name']}: {c['column_type']}")
            docs.append(
                {
                    "doc_id": f"schema:{table}",
                    "type": "schema",
                    "text": "\n".join(lines),
                    "metadata": {"kind": "schema", "table": table},
                }
            )

        if self._qr is not None:
            docs.extend(self._qr.to_vector_docs())

        vecs = self._embedder.embed([d["text"] for d in docs])
        self._vs.upsert(
            ids=[d["doc_id"] for d in docs],
            vectors=vecs,
            texts=[d["text"] for d in docs],
            metadatas=[d["metadata"] for d in docs],
        )
        return IndexStats(docs_upserted=len(docs))

    def index_rows(self, *, table: str, limit: int = 2000, pk: str = "id") -> IndexStats:
        # Keep it safe/cheap: only index up to N rows per table for now.
        rows = self._db.query(f"SELECT * FROM `{table}` LIMIT %s", (int(limit),))
        docs = []
        for r in rows:
            rid = r.get(pk)
            doc_id = f"row:{table}:{rid}"
            # Make a concise summary: prioritize no/name/status/time/price/count if present.
            keys = ["no", "name", "status", "create_time", "update_time", "order_time", "in_time", "out_time", "total_price", "total_count"]
            parts = []
            for k in keys:
                if k in r and r[k] is not None:
                    parts.append(f"{k}={r[k]}")
            # Fallback: include small subset of fields
            if not parts:
                for k in list(r.keys())[:12]:
                    if r[k] is not None:
                        parts.append(f"{k}={r[k]}")
            text = f"{table} {pk}={rid}\n" + "\n".join(parts)
            docs.append(
                {
                    "doc_id": doc_id,
                    "type": "row",
                    "text": text,
                    "metadata": {"kind": "row", "table": table, "pk": pk, "id": rid},
                }
            )

        vecs = self._embedder.embed([d["text"] for d in docs])
        self._vs.upsert(
            ids=[d["doc_id"] for d in docs],
            vectors=vecs,
            texts=[d["text"] for d in docs],
            metadatas=[d["metadata"] for d in docs],
        )
        return IndexStats(docs_upserted=len(docs))

    def index_all_rows(self, *, limit_per_table: int = 500, pk: str = "id") -> IndexStats:
        # NOTE: PyMySQL uses printf-style formatting; avoid literal '%' in SQL strings.
        tables = self._db.query(
            "SELECT TABLE_NAME AS table_name FROM information_schema.tables WHERE table_schema=%s AND table_name LIKE %s",
            (self._schema, r"erp\_%"),
        )
        total = 0
        for r in tables:
            table = r["table_name"]
            try:
                total += self.index_rows(table=table, limit=limit_per_table, pk=pk).docs_upserted
            except Exception:
                # Best-effort: skip tables that can't be indexed due to missing pk or other constraints.
                continue
        return IndexStats(docs_upserted=total)
