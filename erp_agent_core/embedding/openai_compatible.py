from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import requests

from ..config import EmbeddingProviderConfig
from .base import EmbeddingClient


class OpenAICompatibleEmbeddingClient(EmbeddingClient):
    """OpenAI-compatible embedding client.

    Assumes endpoints like:
    - POST {base_url}/v1/embeddings
    """

    def __init__(self, cfg: EmbeddingProviderConfig, *, timeout_s: float = 60.0):
        if not cfg.base_url or not cfg.api_key:
            raise ValueError("openai_compatible embedding requires base_url and api_key")
        self._cfg = cfg
        self._timeout_s = timeout_s

    def embed(self, texts: list[str]) -> list[list[float]]:
        base = str(self._cfg.base_url).rstrip("/")
        if base.endswith("/v1"):
            url = base + "/embeddings"
        else:
            url = base + "/v1/embeddings"
        payload: dict[str, Any] = {
            "model": self._cfg.model,
            "input": texts,
            **(self._cfg.params or {}),
        }
        headers = {"Authorization": f"Bearer {self._cfg.api_key}"}
        resp = requests.post(url, json=payload, headers=headers, timeout=self._timeout_s)
        resp.raise_for_status()
        data = resp.json()
        # Standard OpenAI response: data=[{embedding: [...]}, ...]
        return [row["embedding"] for row in data["data"]]
