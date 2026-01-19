from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from .base import Cache


def _json_default(o: Any) -> Any:
    try:
        import datetime as _dt

        if isinstance(o, (_dt.datetime, _dt.date)):
            return o.isoformat()
    except Exception:
        pass
    try:
        from decimal import Decimal

        if isinstance(o, Decimal):
            return float(o)
    except Exception:
        pass
    if isinstance(o, (bytes, bytearray, memoryview)):
        return None
    return str(o)


class SQLiteCache(Cache):
    """SQLite-backed TTL cache for small/medium cached query results."""

    def __init__(self, path: str):
        self._path = path
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=30)

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache (
                  key TEXT PRIMARY KEY,
                  expires_at REAL NOT NULL,
                  value_json TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cache_exp ON cache(expires_at)")
            conn.commit()
        finally:
            conn.close()

    def get(self, key: str) -> Any | None:
        now = time.time()
        conn = self._connect()
        try:
            cur = conn.execute("SELECT expires_at, value_json FROM cache WHERE key=?", (key,))
            row = cur.fetchone()
            if not row:
                return None
            exp, js = float(row[0]), row[1]
            if exp < now:
                conn.execute("DELETE FROM cache WHERE key=?", (key,))
                conn.commit()
                return None
            return json.loads(js)
        finally:
            conn.close()

    def set(self, key: str, value: Any, *, ttl_s: int) -> None:
        exp = time.time() + max(1, int(ttl_s))
        js = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_json_default)
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO cache(key,expires_at,value_json) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET expires_at=excluded.expires_at, value_json=excluded.value_json",
                (key, exp, js),
            )
            conn.commit()
        finally:
            conn.close()

    def delete(self, key: str) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM cache WHERE key=?", (key,))
            conn.commit()
        finally:
            conn.close()

    def clear(self) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM cache")
            conn.commit()
        finally:
            conn.close()
