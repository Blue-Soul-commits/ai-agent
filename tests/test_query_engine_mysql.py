import unittest

from erp_agent_core.cache.memory_cache import MemoryCache
from erp_agent_core.config import MySQLConfig
from erp_agent_core.db.mysql import MySQLDatabase
from erp_agent_core.query_engine import QueryEngine, QueryRegistry, register_table_queries


class TestQueryEngineMySQL(unittest.TestCase):
    def test_generated_list_query_runs(self):
        db_cfg = MySQLConfig(
            host="localhost",
            port=3306,
            user="root",
            password="root",
            database="intelligent_customer_service",
        )
        db = MySQLDatabase(db_cfg)
        reg = QueryRegistry()
        try:
            register_table_queries(db, reg, schema=db_cfg.database)
        except Exception as e:
            raise unittest.SkipTest(f"MySQL not available for integration test: {type(e).__name__}: {e}") from e

        eng = QueryEngine(db=db, registry=reg, cache=MemoryCache(max_entries=64))
        # This table exists in the seeded dataset.
        res = eng.execute(query_id="erp_purchase_order.list", params={"tenant_id": 1})
        self.assertIn("rows", res)
        self.assertIsInstance(res["rows"], list)


if __name__ == "__main__":
    unittest.main()
