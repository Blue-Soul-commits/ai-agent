from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from typing import Any

from .base import VectorStore, VectorStoreQueryResult


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    denom = math.sqrt(na) * math.sqrt(nb)
    return dot / denom if denom else 0.0


class SQLiteVectorStore(VectorStore):
    """Simple local vector store in SQLite.

    - Stores vectors as JSON arrays.
    - Queries are brute-force cosine similarity (fine for dev / small-medium corpora).
    """

    def __init__(self, path: str | Path, *, namespace: str = "default"):
        self._path = str(path)
        self._namespace = namespace
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        # Keep defaults for maximum portability (WAL can keep files open on Windows).
        return sqlite3.connect(self._path, timeout=30)

    def _init_db(self) -> None:
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vectors (
                  namespace TEXT NOT NULL,
                  id TEXT NOT NULL,
                  vector_json TEXT NOT NULL,
                  text TEXT NULL,
                  metadata_json TEXT NOT NULL,
                  PRIMARY KEY (namespace, id)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_vectors_ns ON vectors(namespace)")
            conn.commit()
        finally:
            conn.close()

    def upsert(
        self,
        *,
        ids: list[str],
        vectors: list[list[float]],
        texts: list[str] | None = None,
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        if len(ids) != len(vectors):
            raise ValueError("ids and vectors must have same length")
        if texts is not None and len(texts) != len(ids):
            raise ValueError("texts must be same length as ids")
        if metadatas is not None and len(metadatas) != len(ids):
            raise ValueError("metadatas must be same length as ids")

        texts = texts or [None] * len(ids)
        metadatas = metadatas or [{} for _ in ids]

        conn = self._connect()
        try:
            conn.executemany(
                """
                INSERT INTO vectors(namespace,id,vector_json,text,metadata_json)
                VALUES (?,?,?,?,?)
                ON CONFLICT(namespace,id) DO UPDATE SET
                  vector_json=excluded.vector_json,
                  text=excluded.text,
                  metadata_json=excluded.metadata_json
                """,
                [
                    (
                        self._namespace,
                        ids[i],
                        json.dumps(vectors[i], ensure_ascii=False),
                        texts[i],
                        json.dumps(metadatas[i], ensure_ascii=False),
                    )
                    for i in range(len(ids))
                ],
            )
            conn.commit()
        finally:
            conn.close()

    def query(
        self,
        *,
        vector: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[VectorStoreQueryResult]:
        where = where or {}

        conn = self._connect()
        try:
            cur = conn.execute(
                "SELECT id, vector_json, text, metadata_json FROM vectors WHERE namespace=?",
                (self._namespace,),
            )
            rows = cur.fetchall()
        finally:
            conn.close()

        results: list[VectorStoreQueryResult] = []
        for _id, vjson, text, mjson in rows:
            meta = json.loads(mjson) if mjson else {}
            if where and any(meta.get(k) != v for k, v in where.items()):
                continue
            v = json.loads(vjson)
            score = _cosine(vector, v)
            results.append(VectorStoreQueryResult(id=_id, score=score, text=text, metadata=meta))

        results.sort(key=lambda r: r.score, reverse=True)
        return results[: max(0, int(top_k))]

    def delete(self, *, ids: list[str]) -> None:
        conn = self._connect()
        try:
            conn.executemany(
                "DELETE FROM vectors WHERE namespace=? AND id=?",
                [(self._namespace, _id) for _id in ids],
            )
            conn.commit()
        finally:
            conn.close()
