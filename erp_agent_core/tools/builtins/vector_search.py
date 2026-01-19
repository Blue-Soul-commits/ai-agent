from __future__ import annotations

from typing import Any

from ...embedding.base import EmbeddingClient
from ...vectorstore.base import VectorStore
from ..base import Tool, ToolContext


class VectorSearchTool(Tool):
    name = "vector.search"
    description = "Semantic search over indexed ERP schema/query specs/rows."
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "top_k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
            "where": {"type": "object", "default": {}},
        },
        "required": ["query"],
        "additionalProperties": False,
    }

    def __init__(self, *, embedder: EmbeddingClient, vectorstore: VectorStore):
        self._embedder = embedder
        self._vs = vectorstore

    def invoke(self, ctx: ToolContext, args: dict[str, Any]) -> Any:
        q = str(args["query"])
        top_k = int(args.get("top_k", 5))
        where = dict(args.get("where") or {})
        qv = self._embedder.embed([q])[0]
        hits = self._vs.query(vector=qv, top_k=top_k, where=where)
        return {
            "hits": [
                {"id": h.id, "score": h.score, "text": h.text, "metadata": h.metadata}
                for h in hits
            ]
        }

