from __future__ import annotations

# Allow running as a script without installing the package.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from erp_agent_core import load_config
from erp_agent_core.embedding.mock_hash import MockHashEmbeddingClient
from erp_agent_core.vectorstore.sqlite_store import SQLiteVectorStore


def main() -> int:
    cfg = load_config("examples/config/app.yml")

    embedder = MockHashEmbeddingClient(cfg.embedding)
    vs = SQLiteVectorStore(cfg.vectorstore.path, namespace=cfg.vectorstore.namespace)

    texts = [
        "erp_purchase_order: 采购订单表，包含供应商、到货时间、金额等",
        "erp_sale_order: 销售订单表，包含客户、到货时间、金额等",
        "erp_stock_record: 库存流水台账，可追溯业务单据",
    ]
    vecs = embedder.embed(texts)
    ids = [f"doc:{i}" for i in range(len(texts))]
    vs.upsert(ids=ids, vectors=vecs, texts=texts, metadatas=[{"kind": "schema"}] * len(texts))

    q = "如何追溯库存变动来源？"
    qv = embedder.embed([q])[0]
    hits = vs.query(vector=qv, top_k=3, where={"kind": "schema"})
    for h in hits:
        print(h.score, h.id, h.text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
