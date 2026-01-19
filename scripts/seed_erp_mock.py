"""Seed mock data into ERP tables.

- Connects to MySQL at localhost:3306 (root/root by default).
- Creates database intelligent_customer_service if missing.
- Creates ONLY erp_* tables from intelligent_customer_service.sql (with MySQL 5.7 compatible charset/collation tweaks)
  if they do not exist.
- Inserts a few thousand rows of coherent mock data (customers/suppliers/products/orders/stock/finance).

This is intentionally deterministic-ish per run_id so re-runs append without unique-key collisions.
"""

from __future__ import annotations

import datetime as dt
import random
import re
import string
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import pymysql

DB_NAME = "intelligent_customer_service"
SQL_DUMP_PATH = Path(__file__).resolve().parents[1] / "intelligent_customer_service.sql"


def now() -> dt.datetime:
    return dt.datetime.now().replace(microsecond=0)


def run_id() -> str:
    # Keeps generated doc numbers unique across runs.
    return dt.datetime.now().strftime("%Y%m%d%H%M%S")


def rand_str(rng: random.Random, n: int) -> str:
    return "".join(rng.choices(string.ascii_uppercase + string.digits, k=n))


def chunked(xs: list[Any], size: int) -> Iterable[list[Any]]:
    for i in range(0, len(xs), size):
        yield xs[i : i + size]


def connect(host: str, port: int, user: str, password: str):
    return pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        charset="utf8mb4",
        autocommit=False,
        cursorclass=pymysql.cursors.Cursor,
    )


def exec_many(conn, sql: str, rows: list[tuple[Any, ...]], batch: int = 1000) -> int:
    total = 0
    with conn.cursor() as cur:
        for part in chunked(rows, batch):
            cur.executemany(sql, part)
            total += cur.rowcount
    return total


def ensure_database(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cur.execute(f"USE `{DB_NAME}`")
    conn.commit()


def list_erp_tables(conn) -> list[str]:
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'erp\\_%'")
        return [r[0] for r in cur.fetchall()]


def table_columns(conn, table: str) -> list[dict[str, Any]]:
    """Return information_schema columns for `table` in the current schema."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              column_name,
              is_nullable,
              column_default,
              extra,
              data_type,
              column_type,
              character_maximum_length
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            ORDER BY ordinal_position
            """,
            (DB_NAME, table),
        )
        cols = []
        for (
            column_name,
            is_nullable,
            column_default,
            extra,
            data_type,
            column_type,
            char_len,
        ) in cur.fetchall():
            cols.append(
                {
                    "name": column_name,
                    "nullable": is_nullable == "YES",
                    "default": column_default,
                    "extra": extra or "",
                    "data_type": (data_type or "").lower(),
                    "column_type": column_type or "",
                    "char_len": char_len,
                }
            )
        return cols


def truncate_erp_tables(conn) -> None:
    tables = list_erp_tables(conn)
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for tname in tables:
            cur.execute(f"TRUNCATE TABLE `{tname}`")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()


def load_ids(conn, table: str, id_col: str = "id", limit: int | None = None) -> list[int]:
    with conn.cursor() as cur:
        sql = f"SELECT `{id_col}` FROM `{table}`"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        cur.execute(sql)
        return [int(r[0]) for r in cur.fetchall()]


def _col_exists(cols: list[dict[str, Any]], name: str) -> bool:
    return any(c["name"] == name for c in cols)


def _required_cols(cols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for c in cols:
        if c["extra"] and "auto_increment" in c["extra"]:
            continue
        if not c["nullable"] and c["default"] is None:
            out.append(c)
    return out


def _next_id(conn, table: str) -> int:
    with conn.cursor() as cur:
        cur.execute(f"SELECT COALESCE(MAX(id), 0) + 1 FROM `{table}`")
        return int(cur.fetchone()[0])


def gen_value(
    rng: random.Random,
    table: str,
    col: dict[str, Any],
    pools: Mapping[str, list[int]],
    rid: str,
    seq: int,
    explicit_id: int | None,
) -> Any:
    name = col["name"]
    dtp = col["data_type"]
    char_len = col["char_len"] or 255

    # Common metadata
    if name == "tenant_id":
        return 1
    if name == "deleted":
        return 0
    if name in ("creator", "updater"):
        return "seed"
    if name in ("create_time", "update_time"):
        return now()

    # Conventional ids
    if name == "id" and explicit_id is not None:
        return explicit_id
    if name.endswith("_id"):
        if name in pools and pools[name]:
            return rng.choice(pools[name])
        return rng.randint(1000, 999999)

    # Conventional numbers/codes
    if name in ("no", "code") or name.endswith("_no"):
        prefix = table.replace("erp_", "").upper()[:6]
        base = f"{prefix}-{rid}-{seq:06d}"
        return base[: min(len(base), int(char_len))]
    if name == "name":
        base = f"{table.replace('erp_', '').upper()} {seq}"
        return base[: min(len(base), int(char_len))]

    # Statuses / flags
    if name in ("status", "check_status"):
        return rng.choice([1, 10, 20, 30, 90])

    # Time fields
    if ("time" in name or name.endswith("_date")) and dtp in ("datetime", "timestamp", "date"):
        t = now() - dt.timedelta(days=rng.randint(0, 90))
        if dtp == "date":
            return t.date()
        return t

    # Amount-like decimals
    if dtp in ("decimal", "numeric"):
        if "percent" in name or name.endswith("_rate"):
            return round(rng.choice([0.0, 0.03, 0.06, 0.09, 0.13]), 6)
        return round(rng.uniform(0, 50000), 6)

    # Integers (respect common MySQL ranges)
    if dtp == "tinyint":
        return rng.randint(0, 100)
    if dtp == "smallint":
        return rng.randint(0, 30000)
    if dtp == "int":
        return rng.randint(0, 2_000_000)
    if dtp == "bigint":
        return rng.randint(0, 2_000_000_000)

    # Strings / text
    if dtp in ("varchar", "char"):
        base = f"{name}_{rid}_{seq}_{rand_str(rng, 6)}"
        return base[: min(len(base), int(char_len))]
    if dtp in ("text", "longtext", "mediumtext"):
        return f"mock {table}.{name} {rid} {seq}"

    # Bits / blobs
    if dtp == "bit":
        return 0
    if dtp in ("blob", "longblob", "mediumblob"):
        return None

    # Fallback
    return None


def seed_generic_table(conn, rng: random.Random, table: str, n: int, pools: Mapping[str, list[int]], rid: str) -> int:
    cols = table_columns(conn, table)
    req = _required_cols(cols)

    insert_cols = [c["name"] for c in req]
    if not insert_cols:
        for cand in ("tenant_id", "create_time", "creator"):
            if _col_exists(cols, cand):
                insert_cols = [cand]
                break
    if not insert_cols:
        return 0

    need_id = any(c["name"] == "id" for c in req)
    next_id = _next_id(conn, table) if need_id else None

    rows: list[tuple[Any, ...]] = []
    for i in range(n):
        explicit = (next_id + i) if next_id is not None else None
        tup = []
        for cname in insert_cols:
            cdef = next(c for c in cols if c["name"] == cname)
            tup.append(gen_value(rng, table, cdef, pools, rid, i, explicit))
        rows.append(tuple(tup))

    placeholders = ",".join(["%s"] * len(insert_cols))
    col_list = ",".join(f"`{c}`" for c in insert_cols)
    sql = f"INSERT INTO `{table}` ({col_list}) VALUES ({placeholders})"
    inserted = exec_many(conn, sql, rows, batch=1000)
    conn.commit()
    return inserted

def _mysql57_tweak_sql(ddl: str) -> str:
    # MySQL 5.7 doesn't know *_0900_* collations, nor utf8mb3 name.
    ddl = ddl.replace("utf8mb4_0900_ai_ci", "utf8mb4_unicode_ci")
    ddl = ddl.replace("utf8mb3", "utf8")
    # Keep bin collations valid.
    ddl = ddl.replace("utf8_bin", "utf8_bin")
    return ddl


def create_erp_tables_from_dump(conn) -> int:
    if not SQL_DUMP_PATH.exists():
        raise SystemExit(f"Missing SQL dump: {SQL_DUMP_PATH}")

    text = SQL_DUMP_PATH.read_text(encoding="utf-8", errors="replace")

    # Grab blocks like:
    # DROP TABLE IF EXISTS `erp_x`;
    # CREATE TABLE `erp_x` (... ) ENGINE = InnoDB ...;
    pat = re.compile(
        r"DROP TABLE IF EXISTS `(?P<name>erp_[^`]+)`;\s*\n"
        r"CREATE TABLE `(?P=name)`\s*\(.*?\)\s*ENGINE\s*=\s*InnoDB.*?;",
        re.S | re.I,
    )

    blocks: list[tuple[str, str, str]] = []
    for m in pat.finditer(text):
        name = m.group("name")
        ddl = _mysql57_tweak_sql(m.group(0))
        # PyMySQL doesn't allow multi-statements by default; split DROP/CREATE.
        drop_stmt = f"DROP TABLE IF EXISTS `{name}`"
        create_idx = ddl.upper().find("CREATE TABLE")
        if create_idx == -1:
            raise SystemExit(f"Bad DDL block for {name}: missing CREATE TABLE")
        create_stmt = ddl[create_idx:].strip().rstrip(";")
        blocks.append((name, drop_stmt, create_stmt))

    if not blocks:
        raise SystemExit("No erp_* DDL blocks found in SQL dump")

    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for name, drop_stmt, create_stmt in blocks:
            cur.execute(drop_stmt)
            cur.execute(create_stmt)
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    return len(blocks)


@dataclass(frozen=True)
class IdPool:
    customers: list[int]
    suppliers: list[int]
    products: list[int]
    warehouses: list[int]
    accounts: list[int]


def seed_base_tables(conn, rng: random.Random, rid: str) -> IdPool:
    t = now()

    # Warehouses
    warehouses = [1000 + i for i in range(20)]
    rows = []
    for wid in warehouses:
        rows.append(
            (
                wid,
                f"WH-{wid}",
                f"Addr {wid}",
                wid,
                None,
                "U001",
                1,
                1,
                "seed",
                t,
                "seed",
                t,
                0,
                1,
            )
        )
    # Columns per dump: id,name,address,sort,remark,principal,status,default_status,creator,create_time,updater,update_time,deleted,tenant_id
    sql = (
        "INSERT INTO erp_warehouse (id,name,address,sort,remark,principal,status,default_status,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, rows)

    # Accounts
    accounts = [2000 + i for i in range(20)]
    rows = []
    for aid in accounts:
        rows.append(
            (
                aid,
                f"ACC-{aid}",
                f"A{rid}{aid}",
                None,  # remark
                1,  # status
                aid,  # sort
                0,  # default_status
                "seed",
                t,
                "seed",
                t,
                0,  # deleted
                1,  # tenant_id
            )
        )
    # id,name,no,remark,status,sort,default_status,creator,create_time,updater,update_time,deleted,tenant_id
    sql = (
        "INSERT INTO erp_account (id,name,no,remark,status,sort,default_status,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, rows)

    # Customers (id is NOT auto-increment in dump)
    customers = [300000 + i for i in range(200)]
    rows = []
    for cid in customers:
        status = 20
        rows.append(
            (
                cid,
                f"Customer {cid}",
                f"C{cid}",
                f"1{rng.randint(3000000000, 3999999999)}",
                f"c{cid}@example.com",
                f"Addr {cid}",
                f"Contact {cid}",
                f"1{rng.randint(3000000000, 3999999999)}",
                None,  # remark
                status,
                cid,  # sort
                None,  # tax_no
                0.13,  # tax_percent
                "MockBank",
                f"{rng.randint(10**15, 10**16-1)}",
                f"TAX{cid}",
                "MockBankAddr",
                1,  # module_id
                "seed",
                t,
                "seed",
                t,
                0,
                1,
                None,  # project_id
                "CN-000000",  # area_id
                "MockArea",  # area_name
            )
        )
    # Keep to columns that exist in the MySQL 5.7-created table (avoid mismatches with the original 8.x dump).
    sql = (
        "INSERT INTO erp_customer (id,name,simple_name,telephone,email,address,contact,mobile,remark,status,sort,tax_no,tax_percent,bank_name,bank_account,bank_code,bank_address,module_id,creator,create_time,updater,update_time,deleted,tenant_id,project_id,area_id,area_name) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, rows, batch=500)

    # Suppliers (also id not auto-increment in dump)
    suppliers = [400000 + i for i in range(120)]
    rows = []
    for sid in suppliers:
        rows.append(
            (
                sid,
                f"Supplier {sid}",
                f"S{sid}",
                f"Addr {sid}",
                f"Contact {sid}",
                f"1{rng.randint(3000000000, 3999999999)}",
                f"1{rng.randint(3000000000, 3999999999)}",
                f"s{sid}@example.com",
                None,  # fax
                None,  # remark
                1,  # status
                sid,  # sort
                None,  # tax_no
                0.13,  # tax_percent
                "MockBank",
                f"{rng.randint(10**15, 10**16-1)}",
                "MockBankAddr",
                None,  # bank_address_phone
                1,  # module_id
                "seed",
                t,
                "seed",
                t,
                0,
                1,
                None,  # project_id
                "CN-000000",  # area_id
                "MockArea",  # area_name
            )
        )
    sql = (
        "INSERT INTO erp_supplier (id,name,simple_name,address,contact,mobile,telephone,email,fax,remark,status,sort,tax_no,tax_percent,bank_name,bank_account,bank_address,bank_address_phone,module_id,creator,create_time,updater,update_time,deleted,tenant_id,project_id,area_id,area_name) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, rows, batch=500)

    # Product unit/category
    units = [10 + i for i in range(6)]
    rows = []
    for uid in units:
        rows.append((uid, f"U{uid:03d}", f"UNIT-{uid}", 1, None, "seed", t, "seed", t, 0, 1, 1))
    sql = (
        "INSERT INTO erp_product_unit (id,code,name,status,remarks,creator,create_time,updater,update_time,deleted,tenant_id,module_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, rows)

    cats = [20 + i for i in range(12)]
    rows = []
    for cid in cats:
        rows.append((cid, 0, f"CAT-{cid}", f"C{cid:03d}", cid, 1, "seed", t, "seed", t, 0, 1, 1, None))
    sql = (
        "INSERT INTO erp_product_category (id,parent_id,name,code,sort,status,creator,create_time,updater,update_time,deleted,tenant_id,module_id,remark) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, rows)

    # Products (id auto-increment in dump, but we supply ids for determinism)
    products = [500000 + i for i in range(600)]
    rows = []
    for pid in products:
        buy = round(rng.uniform(1, 300), 6)
        sale = round(buy * rng.uniform(1.05, 1.8), 6)
        rows.append(
            (
                pid,
                f"Product {pid}",
                f"BC{pid}",
                rng.choice(cats),
                rng.choice(units),
                1,
                f"STD-{rng.randint(1,20)}",
                None,
                rng.randint(0, 365),
                round(rng.uniform(0.1, 5.0), 6),  # weight
                buy,
                sale,
                round(sale * 0.95, 6),  # min_price
                "seed",
                t,
                "seed",
                t,
                0,
                1,
                1,  # module_id
            )
        )

    sql = (
        "INSERT INTO erp_product (id,name,bar_code,category_id,unit_id,status,standard,remark,expiry_day,weight,purchase_price,sale_price,min_price,creator,create_time,updater,update_time,deleted,tenant_id,module_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, rows, batch=500)

    conn.commit()
    return IdPool(customers=customers, suppliers=suppliers, products=products, warehouses=warehouses, accounts=accounts)


def seed_purchase(conn, rng: random.Random, rid: str, ids: IdPool) -> tuple[list[int], list[tuple[int, str]]]:
    """Returns (purchase_order_ids, [(order_id, order_no), ...])."""

    t = now()
    order_ids: list[int] = []
    order_refs: list[tuple[int, str]] = []

    order_rows = []
    item_rows = []

    # purchase order statuses are domain-specific; keep as small ints.
    for i in range(800):
        oid = 600000 + i
        ono = f"PO-{rid}-{i:05d}"
        order_ids.append(oid)
        order_refs.append((oid, ono))

        supplier_id = rng.choice(ids.suppliers)
        account_id = rng.choice(ids.accounts)
        order_time = t - dt.timedelta(days=rng.randint(0, 60))

        order_rows.append(
            (
                oid,
                ono,
                rng.choice([10, 20, 30]),
                supplier_id,
                f"Supplier {supplier_id}",
                account_id,
                order_time,
                order_time + dt.timedelta(days=rng.randint(1, 15)),
                None,
                None,
                None,
                None,
                None,
                None,
                rng.choice([None, 9001, 9002]),
                rng.choice([None, "PUR", "OPS"]),
                rng.choice([None, 9101, 9102]),
                rng.choice([None, "buyerA", "buyerB"]),
                None,
                None,
                "seed",
                order_time,
                "seed",
                t,
                0,
                1,
                None,
                1,
            )
        )

        # 3-6 items
        for j in range(rng.randint(3, 6)):
            iid = 7000000 + i * 10 + j
            pid = rng.choice(ids.products)
            unit_id = rng.randint(10, 15)
            price = round(rng.uniform(1, 500), 6)
            cnt = round(rng.uniform(1, 30), 6)
            total = round(price * cnt, 6)
            tax_p = 0.13
            tax_price = round(total * tax_p, 6)

            item_rows.append(
                (
                    iid,
                    oid,
                    pid,
                    unit_id,
                    price,
                    cnt,
                    round(rng.uniform(0.1, 3.0), 2),
                    f"STD-{rng.randint(1,20)}",
                    round(rng.uniform(0, 20), 2),
                    round(total - rng.uniform(0, 20), 2),
                    None,
                    total,
                    tax_p,
                    tax_price,
                    None,
                    round(cnt * rng.uniform(0, 1), 6),
                    round(cnt * rng.uniform(0, 0.2), 6),
                    "seed",
                    order_time,
                    "seed",
                    t,
                    0,
                    None,
                    1,
                    None,
                )
            )

    sql = (
        "INSERT INTO erp_purchase_order (id,no,status,supplier_id,supplier_name,account_id,order_time,arrival_time,"
        "sale_order_id,sale_order_no,contract_id,contract_no,contract_name,express_no,purchase_dept_id,purchase_dept,purchase_by_id,purchase_by,"
        "file_url,remark,creator,create_time,updater,update_time,deleted,tenant_id,project_id,module_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, order_rows, batch=500)

    sql = (
        "INSERT INTO erp_purchase_order_items (id,order_id,product_id,product_unit_id,product_price,count,weight,standard,subtract,deal,"
        "descriptions,total_price,tax_percent,tax_price,remark,in_count,return_count,creator,create_time,updater,update_time,deleted,module_id,tenant_id,project_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, item_rows, batch=1000)

    conn.commit()
    return order_ids, order_refs


def seed_sale(conn, rng: random.Random, rid: str, ids: IdPool) -> tuple[list[int], list[tuple[int, str]]]:
    t = now()

    order_ids: list[int] = []
    order_refs: list[tuple[int, str]] = []
    order_rows = []
    item_rows = []

    for i in range(800):
        oid = 610000 + i
        ono = f"SO-{rid}-{i:05d}"
        order_ids.append(oid)
        order_refs.append((oid, ono))

        customer_id = rng.choice(ids.customers)
        account_id = rng.choice(ids.accounts)
        order_time = t - dt.timedelta(days=rng.randint(0, 60))

        order_rows.append(
            (
                oid,
                ono,
                rng.choice([10, 20, 30]),
                customer_id,
                f"Customer {customer_id}",
                account_id,
                rng.choice([1001, 1002, None]),
                rng.choice([2001, 2002, None]),
                order_time,
                order_time + dt.timedelta(days=rng.randint(1, 10)),
                None,
                None,
                "seed",
                order_time,
                "seed",
                t,
                0,
                1,
                None,
                None,
                None,
                None,
                None,
            )
        )

        for j in range(rng.randint(3, 6)):
            iid = 7100000 + i * 10 + j
            pid = rng.choice(ids.products)
            unit_id = rng.randint(10, 15)
            price = round(rng.uniform(1, 500), 6)
            cnt = round(rng.uniform(1, 30), 6)
            total = round(price * cnt, 6)
            tax_p = 0.13
            tax_price = round(total * tax_p, 6)
            item_rows.append(
                (
                    iid,
                    oid,
                    pid,
                    unit_id,
                    price,
                    cnt,
                    total,
                    tax_p,
                    tax_price,
                    None,  # remark
                    round(cnt * rng.uniform(0, 1), 6),  # out_count
                    round(cnt * rng.uniform(0, 0.2), 6),  # return_count
                    "seed",
                    order_time,
                    "seed",
                    t,
                    0,
                    1,
                    None,  # project_id
                    1,  # module_id
                    f"STD-{rng.randint(1,20)}",
                )
            )

    sql = (
        "INSERT INTO erp_sale_order (id,no,status,customer_id,customer_name,account_id,sale_dept_id,sale_user_id,order_time,arrive_time,file_url,remark,"
        "creator,create_time,updater,update_time,deleted,tenant_id,project_id,module_id,contract_sales_id,contract_sales_no,contract_sales_name) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, order_rows, batch=500)

    sql = (
        "INSERT INTO erp_sale_order_items (id,order_id,product_id,product_unit_id,product_price,count,total_price,tax_percent,tax_price,remark,out_count,return_count,"
        "creator,create_time,updater,update_time,deleted,tenant_id,project_id,module_id,standard) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, item_rows, batch=1000)

    conn.commit()
    return order_ids, order_refs


def seed_in_out(conn, rng: random.Random, rid: str, ids: IdPool, purchase_refs, sale_refs) -> None:
    t = now()

    # Purchase in + items
    in_rows = []
    in_item_rows = []
    for i, (oid, ono) in enumerate(purchase_refs[:500]):
        pid = 800000 + i
        pno = f"PIN-{rid}-{i:05d}"
        supplier_id = rng.choice(ids.suppliers)
        account_id = rng.choice(ids.accounts)
        in_time = t - dt.timedelta(days=rng.randint(0, 60))
        total_count = round(rng.uniform(10, 200), 6)
        total_price = round(rng.uniform(100, 50000), 6)
        payment_price = round(total_price * rng.uniform(0, 1), 6)
        in_rows.append(
            (
                pid,  # id
                pno,  # no
                rng.choice([10, 20]),  # status
                supplier_id,
                account_id,
                in_time,
                oid,
                ono,
                total_count,
                total_price,
                payment_price,
                total_price,  # total_product_price
                round(total_price * 0.13, 6),  # total_tax_price
                0.0,  # discount_percent
                0.0,  # discount_price
                0.0,  # other_price
                None,  # file_url
                None,  # remark
                "seed",
                in_time,
                "seed",
                t,
                0,
                1,
            )
        )

        for j in range(rng.randint(2, 6)):
            iid = 9000000 + i * 10 + j
            wh = rng.choice(ids.warehouses)
            prod = rng.choice(ids.products)
            unit = rng.randint(10, 15)
            price = round(rng.uniform(1, 500), 6)
            cnt = round(rng.uniform(1, 50), 6)
            tp = round(price * cnt, 6)
            in_item_rows.append(
                (
                    iid,
                    pid,
                    rng.randint(7000000, 7005000),
                    wh,
                    prod,
                    unit,
                    price,
                    cnt,
                    tp,
                    0.13,
                    round(tp * 0.13, 6),
                    None,
                    "seed",
                    in_time,
                    "seed",
                    t,
                    0,
                    1,
                )
            )

    sql = (
        "INSERT INTO erp_purchase_in (id,no,status,supplier_id,account_id,in_time,order_id,order_no,total_count,total_price,payment_price,total_product_price,total_tax_price,"
        "discount_percent,discount_price,other_price,file_url,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, in_rows, batch=500)

    sql = (
        "INSERT INTO erp_purchase_in_items (id,in_id,order_item_id,warehouse_id,product_id,product_unit_id,product_price,count,total_price,tax_percent,tax_price,remark,"
        "creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, in_item_rows, batch=1000)

    # Sale out + items
    out_rows = []
    out_item_rows = []
    for i, (oid, ono) in enumerate(sale_refs[:500]):
        sid = 820000 + i
        sno = f"SOUT-{rid}-{i:05d}"
        customer_id = rng.choice(ids.customers)
        account_id = rng.choice(ids.accounts)
        out_time = t - dt.timedelta(days=rng.randint(0, 60))
        total_count = round(rng.uniform(10, 200), 6)
        total_price = round(rng.uniform(100, 50000), 6)
        receipt_price = round(total_price * rng.uniform(0, 1), 6)
        out_rows.append(
            (
                sid,  # id
                sno,  # no
                rng.choice([10, 20]),  # status
                customer_id,
                account_id,
                rng.choice([None, 2001, 2002]),  # sale_user_id
                out_time,
                oid,
                ono,
                total_count,
                total_price,
                receipt_price,
                total_price,  # total_product_price
                round(total_price * 0.13, 6),  # total_tax_price
                0.0,  # discount_percent
                0.0,  # discount_price
                0.0,  # other_price
                None,  # file_url
                None,  # remark
                "seed",
                out_time,
                "seed",
                t,
                0,
                1,
            )
        )

        for j in range(rng.randint(2, 6)):
            iid = 9200000 + i * 10 + j
            wh = rng.choice(ids.warehouses)
            prod = rng.choice(ids.products)
            unit = rng.randint(10, 15)
            price = round(rng.uniform(1, 500), 6)
            cnt = round(rng.uniform(1, 50), 6)
            tp = round(price * cnt, 6)
            out_item_rows.append(
                (
                    iid,
                    sid,
                    rng.randint(7100000, 7105000),
                    wh,
                    prod,
                    unit,
                    price,
                    cnt,
                    tp,
                    0.13,
                    round(tp * 0.13, 6),
                    None,
                    "seed",
                    out_time,
                    "seed",
                    t,
                    0,
                    1,
                )
            )

    sql = (
        "INSERT INTO erp_sale_out (id,no,status,customer_id,account_id,sale_user_id,out_time,order_id,order_no,total_count,total_price,receipt_price,total_product_price,total_tax_price,"
        "discount_percent,discount_price,other_price,file_url,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, out_rows, batch=500)

    sql = (
        "INSERT INTO erp_sale_out_items (id,out_id,order_item_id,warehouse_id,product_id,product_unit_id,product_price,count,total_price,tax_percent,tax_price,remark,"
        "creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, out_item_rows, batch=1000)

    conn.commit()


def seed_stock_and_finance(conn, rng: random.Random, rid: str, ids: IdPool) -> None:
    t = now()

    # Stock in/out/move/check heads and items (a few hundred)
    stock_in_rows = []
    stock_in_item_rows = []
    for i in range(200):
        hid = 900000 + i
        no = f"STIN-{rid}-{i:05d}"
        in_time = t - dt.timedelta(days=rng.randint(0, 30))
        sup = rng.choice(ids.suppliers)
        head_cnt = 0.0
        head_total = 0.0
        for j in range(rng.randint(1, 4)):
            iid = 9300000 + i * 10 + j
            wh = rng.choice(ids.warehouses)
            prod = rng.choice(ids.products)
            unit = rng.randint(10, 15)
            price = round(rng.uniform(1, 500), 6)
            cnt = round(rng.uniform(1, 50), 6)
            total = round(price * cnt, 6)
            head_cnt += float(cnt)
            head_total += float(total)
            stock_in_item_rows.append((iid, hid, wh, prod, unit, price, cnt, total, None, "seed", in_time, "seed", t, 0, 1))
        stock_in_rows.append(
            (
                hid,
                no,
                sup,
                in_time,
                round(head_cnt, 6),
                round(head_total, 6),
                20,  # status
                None,
                None,
                "seed",
                in_time,
                "seed",
                t,
                0,
                1,
            )
        )

    sql = (
        "INSERT INTO erp_stock_in (id,no,supplier_id,in_time,total_count,total_price,status,remark,file_url,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, stock_in_rows, batch=500)

    sql = (
        "INSERT INTO erp_stock_in_item (id,in_id,warehouse_id,product_id,product_unit_id,product_price,count,total_price,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, stock_in_item_rows, batch=1000)

    stock_out_rows = []
    stock_out_item_rows = []
    for i in range(200):
        hid = 910000 + i
        no = f"STOUT-{rid}-{i:05d}"
        out_time = t - dt.timedelta(days=rng.randint(0, 30))
        cust = rng.choice(ids.customers)
        head_cnt = 0.0
        head_total = 0.0
        for j in range(rng.randint(1, 4)):
            iid = 9400000 + i * 10 + j
            wh = rng.choice(ids.warehouses)
            prod = rng.choice(ids.products)
            unit = rng.randint(10, 15)
            price = round(rng.uniform(1, 500), 6)
            cnt = round(rng.uniform(1, 50), 6)
            total = round(price * cnt, 6)
            head_cnt += float(cnt)
            head_total += float(total)
            stock_out_item_rows.append((iid, hid, wh, prod, unit, price, cnt, total, None, "seed", out_time, "seed", t, 0, 1))
        stock_out_rows.append(
            (
                hid,
                no,
                cust,
                out_time,
                round(head_cnt, 6),
                round(head_total, 6),
                20,  # status
                None,
                None,
                "seed",
                out_time,
                "seed",
                t,
                0,
                1,
            )
        )

    sql = (
        "INSERT INTO erp_stock_out (id,no,customer_id,out_time,total_count,total_price,status,remark,file_url,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, stock_out_rows, batch=500)

    sql = (
        "INSERT INTO erp_stock_out_item (id,out_id,warehouse_id,product_id,product_unit_id,product_price,count,total_price,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, stock_out_item_rows, batch=1000)

    # Stock record: one per in/out item
    stock_record_rows = []
    rec_id = 9600000
    for row in stock_in_item_rows:
        iid, in_id, wh, prod, _unit, _price, cnt, _total, *_ = row
        stock_record_rows.append(
            (rec_id, prod, wh, cnt, cnt, 1, in_id, iid, f"STIN-{in_id}", "seed", t, "seed", t, 0, 1)
        )
        rec_id += 1
    for row in stock_out_item_rows:
        iid, out_id, wh, prod, _unit, _price, cnt, _total, *_ = row
        stock_record_rows.append(
            (rec_id, prod, wh, -cnt, -cnt, 2, out_id, iid, f"STOUT-{out_id}", "seed", t, "seed", t, 0, 1)
        )
        rec_id += 1

    sql = (
        "INSERT INTO erp_stock_record (id,product_id,warehouse_id,count,total_count,biz_type,biz_id,biz_item_id,biz_no,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, stock_record_rows, batch=1000)

    # Finance receipt/payment (a few hundred)
    receipt_rows = []
    receipt_item_rows = []
    for i in range(300):
        rid_i = 970000 + i
        no = f"RCPT-{rid}-{i:05d}"
        rtime = t - dt.timedelta(days=rng.randint(0, 60))
        cust = rng.choice(ids.customers)
        acc = rng.choice(ids.accounts)
        total = round(rng.uniform(100, 30000), 6)
        discount = round(total * rng.uniform(0, 0.05), 6)
        receipt_price = round(total - discount, 6)
        receipt_rows.append(
            (
                rid_i,
                no,
                20,
                rtime,
                None,  # finance_user_id
                cust,
                acc,
                total,
                discount,
                receipt_price,
                None,  # remark
                "seed",
                rtime,
                "seed",
                t,
                0,
                1,
            )
        )
        # 1-3 items referencing random biz ids
        for j in range(rng.randint(1, 3)):
            iid = 9800000 + i * 10 + j
            biz_id = rng.choice([610000, 600000]) + rng.randint(0, 799)
            biz_type = rng.choice([1, 2, 3])
            part_total = round(total / (j + 1), 6)
            part_price = round(receipt_price / (j + 1), 6)
            receipt_item_rows.append(
                (
                    iid,
                    rid_i,
                    biz_type,
                    biz_id,
                    f"BIZ-{biz_type}-{biz_id}",
                    part_total,
                    round(part_total * rng.uniform(0, 0.8), 6),  # receipted_price
                    part_price,
                    None,
                    "seed",
                    rtime,
                    "seed",
                    t,
                    0,
                    1,
                )
            )

    sql = (
        "INSERT INTO erp_finance_receipt (id,no,status,receipt_time,finance_user_id,customer_id,account_id,total_price,discount_price,receipt_price,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, receipt_rows, batch=500)

    sql = (
        "INSERT INTO erp_finance_receipt_item (id,receipt_id,biz_type,biz_id,biz_no,total_price,receipted_price,receipt_price,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, receipt_item_rows, batch=1000)

    payment_rows = []
    payment_item_rows = []
    for i in range(300):
        pid_i = 971000 + i
        no = f"PAY-{rid}-{i:05d}"
        ptime = t - dt.timedelta(days=rng.randint(0, 60))
        sup = rng.choice(ids.suppliers)
        acc = rng.choice(ids.accounts)
        total = round(rng.uniform(100, 30000), 6)
        discount = round(total * rng.uniform(0, 0.05), 6)
        payment_price = round(total - discount, 6)
        payment_rows.append(
            (
                pid_i,
                no,
                20,
                ptime,
                None,  # finance_user_id
                sup,
                acc,
                total,
                discount,
                payment_price,
                None,
                "seed",
                ptime,
                "seed",
                t,
                0,
                1,
            )
        )
        for j in range(rng.randint(1, 3)):
            iid = 9900000 + i * 10 + j
            biz_id = 600000 + rng.randint(0, 799)
            biz_type = rng.choice([1, 2, 3])
            part_total = round(total / (j + 1), 6)
            part_price = round(payment_price / (j + 1), 6)
            payment_item_rows.append(
                (
                    iid,
                    pid_i,
                    biz_type,
                    biz_id,
                    f"BIZ-{biz_type}-{biz_id}",
                    part_total,
                    round(part_total * rng.uniform(0, 0.8), 6),  # paid_price
                    part_price,
                    None,
                    "seed",
                    ptime,
                    "seed",
                    t,
                    0,
                    1,
                )
            )

    sql = (
        "INSERT INTO erp_finance_payment (id,no,status,payment_time,finance_user_id,supplier_id,account_id,total_price,discount_price,payment_price,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, payment_rows, batch=500)

    sql = (
        "INSERT INTO erp_finance_payment_item (id,payment_id,biz_type,biz_id,biz_no,total_price,paid_price,payment_price,remark,creator,create_time,updater,update_time,deleted,tenant_id) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    exec_many(conn, sql, payment_item_rows, batch=1000)

    conn.commit()


def seed_remaining_erp_tables(conn, rng: random.Random, rid: str, seeded: set[str]) -> None:
    """Populate remaining erp_* tables with generic mock rows.

    Best-effort: uses information_schema to determine required columns and fills
    them with plausible values. It does not guarantee full business validity.
    """
    all_tables = list_erp_tables(conn)
    remaining = [t for t in all_tables if t not in seeded]

    pools: dict[str, list[int]] = {}
    for col_name, table_name in [
        ("customer_id", "erp_customer"),
        ("supplier_id", "erp_supplier"),
        ("product_id", "erp_product"),
        ("warehouse_id", "erp_warehouse"),
        ("account_id", "erp_account"),
        ("project_id", "erp_project"),
        ("transport_company_id", "erp_transport_company"),
        ("fund_side_id", "erp_fund_side"),
    ]:
        if table_name in all_tables:
            try:
                pools[col_name] = load_ids(conn, table_name)
            except Exception:
                pools[col_name] = []

    # Seed a few foundational tables first.
    for base_table in ["erp_project", "erp_transport_company", "erp_fund_side"]:
        if base_table in remaining:
            seed_generic_table(conn, rng, base_table, 200, pools, rid)
            seeded.add(base_table)

    # Refresh pools for ids that may have been created in this pass.
    for col_name, table_name in [
        ("project_id", "erp_project"),
        ("transport_company_id", "erp_transport_company"),
        ("fund_side_id", "erp_fund_side"),
    ]:
        if table_name in all_tables:
            try:
                pools[col_name] = load_ids(conn, table_name)
            except Exception:
                pass

    remaining = [t for t in all_tables if t not in seeded]
    for table in remaining:
        tn = table.lower()
        if any(k in tn for k in ["_item", "_items", "_order", "_record", "_mapping_relation"]):
            n = 800
        elif any(k in tn for k in ["invoice", "contract", "stock_", "finance_", "logistics_", "goods_"]):
            n = 300
        else:
            n = 200
        seed_generic_table(conn, rng, table, n, pools, rid)
        seeded.add(table)


def main() -> int:
    host = "localhost"
    port = 3306
    user = "root"
    password = "root"

    rid = run_id()
    rng = random.Random(1337)

    conn = connect(host, port, user, password)
    try:
        ensure_database(conn)
        tables = list_erp_tables(conn)
        if not tables:
            created = create_erp_tables_from_dump(conn)
            print(f"Created {created} erp_* tables in {DB_NAME}")
        else:
            print(f"Found existing erp_* tables: {len(tables)}")

        # Reset all erp_* tables so the script is rerunnable.
        truncate_erp_tables(conn)

        ids = seed_base_tables(conn, rng, rid)
        print("Seeded base tables")

        _, purchase_refs = seed_purchase(conn, rng, rid, ids)
        print("Seeded purchase orders")

        _, sale_refs = seed_sale(conn, rng, rid, ids)
        print("Seeded sale orders")

        seed_in_out(conn, rng, rid, ids, purchase_refs, sale_refs)
        print("Seeded purchase_in & sale_out")

        seed_stock_and_finance(conn, rng, rid, ids)
        print("Seeded stock & finance")

        seeded_tables = {
            "erp_warehouse",
            "erp_account",
            "erp_customer",
            "erp_supplier",
            "erp_product_unit",
            "erp_product_category",
            "erp_product",
            "erp_purchase_order",
            "erp_purchase_order_items",
            "erp_sale_order",
            "erp_sale_order_items",
            "erp_purchase_in",
            "erp_purchase_in_items",
            "erp_sale_out",
            "erp_sale_out_items",
            "erp_stock_in",
            "erp_stock_in_item",
            "erp_stock_out",
            "erp_stock_out_item",
            "erp_stock_record",
            "erp_finance_receipt",
            "erp_finance_receipt_item",
            "erp_finance_payment",
            "erp_finance_payment_item",
        }
        seed_remaining_erp_tables(conn, rng, rid, seeded_tables)
        print("Seeded remaining erp_* tables")

        # Quick counts
        with conn.cursor() as cur:
            cur.execute(
                "SELECT (SELECT COUNT(*) FROM erp_purchase_order) po, (SELECT COUNT(*) FROM erp_purchase_order_items) poi, (SELECT COUNT(*) FROM erp_sale_order) so, (SELECT COUNT(*) FROM erp_sale_order_items) soi"
            )
            po, poi, so, soi = cur.fetchone()
            print(f"Counts: purchase_order={po}, purchase_order_items={poi}, sale_order={so}, sale_order_items={soi}")

        conn.commit()
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
