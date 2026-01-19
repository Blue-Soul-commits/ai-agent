"""Add common secondary indexes for ERP tables to speed up reads.

This is best-effort and safe to re-run:
- Checks information_schema.statistics before creating an index.
- Only adds indexes on common filter columns: tenant_id/no/name/status/create_time/update_time and *_id.
"""

from __future__ import annotations

import re

import pymysql


def connect():
    return pymysql.connect(host="localhost", port=3306, user="root", password="root", charset="utf8mb4", autocommit=True)


def has_index(cur, schema: str, table: str, index_name: str) -> bool:
    cur.execute(
        """
        SELECT 1
        FROM information_schema.statistics
        WHERE table_schema=%s AND table_name=%s AND index_name=%s
        LIMIT 1
        """,
        (schema, table, index_name),
    )
    return cur.fetchone() is not None


def main() -> int:
    schema = "intelligent_customer_service"
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema=%s AND table_name LIKE 'erp\\_%'",
                (schema,),
            )
            tables = [r[0] for r in cur.fetchall()]

            for table in tables:
                cur.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
                    (schema, table),
                )
                cols = {r[0] for r in cur.fetchall()}

                candidates = []
                for c in ["tenant_id", "status", "create_time", "update_time", "no", "name", "deleted"]:
                    if c in cols:
                        candidates.append(c)
                for c in cols:
                    if c.endswith("_id") and c not in candidates:
                        candidates.append(c)

                # Add single-column indexes for candidates (conservative).
                for c in candidates:
                    idx = f"idx_{c}"
                    idx = re.sub(r"[^a-zA-Z0-9_]", "_", idx)
                    if has_index(cur, schema, table, idx):
                        continue
                    try:
                        cur.execute(f"ALTER TABLE `{schema}`.`{table}` ADD INDEX `{idx}` (`{c}`)")
                    except Exception:
                        # Some columns (like longtext) can't be indexed; ignore.
                        continue

        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())

