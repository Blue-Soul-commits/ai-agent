from __future__ import annotations

import hashlib
import math

from ..config import EmbeddingProviderConfig
from .base import EmbeddingClient


class MockHashEmbeddingClient(EmbeddingClient):
    """Deterministic local embedding generator.

    Useful for local dev/tests without calling a real embedding service.
    """

    def __init__(self, cfg: EmbeddingProviderConfig):
        self._dims = cfg.dims or 256

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for t in texts:
            h = hashlib.sha256(t.encode("utf-8")).digest()
            vec = []
            # Expand deterministically via repeated hashing.
            cur = h
            while len(vec) < self._dims:
                cur = hashlib.sha256(cur).digest()
                for b in cur:
                    vec.append((b / 255.0) * 2.0 - 1.0)
                    if len(vec) >= self._dims:
                        break
            # L2 normalize for cosine similarity stability.
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            out.append([x / norm for x in vec])
        return out

