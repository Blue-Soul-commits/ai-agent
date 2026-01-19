from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


Domain = Literal["master", "purchase", "sale", "stock", "finance", "invoice", "contract", "other"]
Task = Literal["list", "detail", "get", "aggregate", "trend", "rank", "explain", "unknown"]
Metric = Literal["amount", "count", "tax", "receipt", "payment", "inventory", "unknown"]
Grain = Literal["none", "day", "week", "month", "customer", "supplier", "product", "warehouse", "unknown"]


@dataclass(frozen=True)
class EntityRef:
    name_or_no: str | None = None
    id: int | None = None


@dataclass(frozen=True)
class Intent:
    domain: Domain = "other"
    task: Task = "unknown"
    entities: dict[str, Any] | None = None
    time_range: dict[str, str | None] | None = None
    metric: Metric = "unknown"
    grain: Grain = "unknown"
    filters: dict[str, Any] | None = None
    ambiguities: list[str] | None = None
    clarify_question: str | None = None

    @staticmethod
    def from_json(obj: dict[str, Any]) -> "Intent":
        return Intent(
            domain=obj.get("domain", "other"),
            task=obj.get("task", "unknown"),
            entities=obj.get("entities"),
            time_range=obj.get("time_range"),
            metric=obj.get("metric", "unknown"),
            grain=obj.get("grain", "unknown"),
            filters=obj.get("filters"),
            ambiguities=obj.get("ambiguities"),
            clarify_question=obj.get("clarify_question"),
        )

    def needs_clarify(self) -> bool:
        if self.clarify_question:
            return True
        if self.ambiguities and len(self.ambiguities) > 0:
            return True
        return False

