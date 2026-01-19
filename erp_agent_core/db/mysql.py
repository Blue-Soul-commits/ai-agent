from __future__ import annotations

from typing import Any

import pymysql

from ..config import MySQLConfig


class MySQLDatabase:
    def __init__(self, cfg: MySQLConfig):
        self._cfg = cfg

    def _connect(self):
        return pymysql.connect(
            host=self._cfg.host,
            port=self._cfg.port,
            user=self._cfg.user,
            password=self._cfg.password,
            database=self._cfg.database,
            charset=self._cfg.charset,
            autocommit=True,
        )

    def query(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute(sql, params or ())
                return list(cur.fetchall())
