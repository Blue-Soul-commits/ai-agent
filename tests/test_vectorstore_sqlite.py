import os
import tempfile
import unittest

from erp_agent_core.vectorstore.sqlite_store import SQLiteVectorStore


class TestSQLiteVectorStore(unittest.TestCase):
    def test_upsert_query_delete(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "vs.sqlite3")
            vs = SQLiteVectorStore(path, namespace="t")

            vs.upsert(
                ids=["a", "b"],
                vectors=[[1.0, 0.0], [0.0, 1.0]],
                texts=["A", "B"],
                metadatas=[{"k": 1}, {"k": 2}],
            )
            hits = vs.query(vector=[1.0, 0.0], top_k=1)
            self.assertEqual(hits[0].id, "a")

            hits = vs.query(vector=[1.0, 0.0], top_k=10, where={"k": 2})
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].id, "b")

            vs.delete(ids=["a"])
            hits = vs.query(vector=[1.0, 0.0], top_k=10)
            self.assertTrue(all(h.id != "a" for h in hits))


if __name__ == "__main__":
    unittest.main()

