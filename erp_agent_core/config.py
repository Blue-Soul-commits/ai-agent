from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, HttpUrl, ValidationError


class LLMProviderConfig(BaseModel):
    kind: Literal["openai_compatible"] = "openai_compatible"
    base_url: HttpUrl
    api_key: str = Field(repr=False)
    model: str
    # Extra params forwarded to the provider (e.g. temperature, max_tokens, etc.)
    params: dict[str, Any] = Field(default_factory=dict)


class EmbeddingProviderConfig(BaseModel):
    kind: Literal["openai_compatible", "mock_hash"] = "openai_compatible"
    base_url: HttpUrl | None = None
    api_key: str | None = Field(default=None, repr=False)
    model: str
    dims: int | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class VectorStoreConfig(BaseModel):
    kind: Literal["sqlite"] = "sqlite"
    path: str = "vectorstore.sqlite3"
    namespace: str = "default"


class ToolingConfig(BaseModel):
    # Placeholder for future tool policy config (allowlist/roles/limits)
    enabled: bool = True


class CacheConfig(BaseModel):
    kind: Literal["memory", "sqlite"] = "memory"
    enabled: bool = True
    ttl_s: int = 30
    max_entries: int = 2048
    sqlite_path: str = "data/query_cache.sqlite3"


class MySQLConfig(BaseModel):
    kind: Literal["mysql"] = "mysql"
    host: str
    port: int = 3306
    user: str
    password: str = Field(repr=False)
    database: str
    charset: str = "utf8mb4"


class AppConfig(BaseModel):
    # llm is used as the default "answer model".
    llm: LLMProviderConfig
    # Optional separate LLM for planning/agentic routing.
    llm_planner: LLMProviderConfig | None = None
    # Optional separate LLM for intent extraction.
    llm_intent: LLMProviderConfig | None = None
    embedding: EmbeddingProviderConfig
    vectorstore: VectorStoreConfig
    tools: ToolingConfig = Field(default_factory=ToolingConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    db: MySQLConfig


def load_config(path: str | Path) -> AppConfig:
    p = Path(path)
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    try:
        return AppConfig.model_validate(data)
    except ValidationError as e:
        # Raise a cleaner error with file context.
        raise ValueError(f"Invalid config file: {p}\n{e}") from e
