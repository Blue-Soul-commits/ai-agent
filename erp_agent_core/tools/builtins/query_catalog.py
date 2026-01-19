from __future__ import annotations

from typing import Any

from ...query_engine.registry import QueryRegistry
from ..base import Tool, ToolContext


class ERPQueryCatalogSearchTool(Tool):
    name = "erp.query_catalog.search"
    description = "Search registered query templates by keyword (query_id/description)."
    input_schema = {
        "type": "object",
        "properties": {
            "q": {"type": "string", "description": "search keyword"},
            "query": {"type": "string", "description": "alias of q"},
            "keyword": {"type": "string", "description": "alias of q"},
            "top_k": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
        },
        "required": [],
        "additionalProperties": False,
    }

    def __init__(self, registry: QueryRegistry):
        self._reg = registry

    def invoke(self, ctx: ToolContext, args: dict[str, Any]) -> Any:  # noqa: ARG002
        qv = args.get("q")
        if qv is None:
            qv = args.get("query")
        if qv is None:
            qv = args.get("keyword")
        if qv is None:
            raise ValueError("Missing required argument: q (or query)")
        q = str(qv).lower().strip()
        top_k = int(args.get("top_k", 10))
        hits = []
        for spec in self._reg.list():
            hay = (spec.query_id + " " + spec.description).lower()
            if q in hay:
                hits.append({"query_id": spec.query_id, "description": spec.description})
        hits = hits[:top_k]
        if not hits:
            # Simple bilingual heuristics for ERP common phrases -> table name
            synonyms = {
                "采购订单": "erp_purchase_order",
                "销售订单": "erp_sale_order",
                "采购入库": "erp_purchase_in",
                "销售出库": "erp_sale_out",
                "出库": "erp_stock_out",
                "入库": "erp_stock_in",
                "收款": "erp_finance_receipt",
                "付款": "erp_finance_payment",
                "库存流水": "erp_stock_record",
                "库存": "erp_stock",
                "客户": "erp_customer",
                "供应商": "erp_supplier",
                "商品": "erp_product",
                "仓库": "erp_warehouse",
                "发票": "erp_invoice",
                "合同": "erp_contract",
            }
            for k, v in synonyms.items():
                if k in q:
                    for spec in self._reg.list():
                        if v in spec.query_id:
                            hits.append({"query_id": spec.query_id, "description": spec.description})
                    break
            hits = hits[:top_k]
        return {"hits": hits, "count": len(hits)}
