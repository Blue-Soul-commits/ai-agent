from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class VectorStoreQueryResult:
    id: str
    score: float
    text: str | None
    metadata: dict[str, Any]


class VectorStore(Protocol):
    def upsert(
        self,
        *,
        ids: list[str],
        vectors: list[list[float]],
        texts: list[str] | None = None,
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        raise NotImplementedError

    def query(
        self,
        *,
        vector: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[VectorStoreQueryResult]:
        raise NotImplementedError

    def delete(self, *, ids: list[str]) -> None:
        raise NotImplementedError

