from __future__ import annotations

import json
import time
from collections import OrderedDict
from typing import Any

from .base import Cache


def _json_default(o: Any) -> Any:
    # Make common DB-returned types JSON-safe.
    try:
        import datetime as _dt

        if isinstance(o, (_dt.datetime, _dt.date)):
            return o.isoformat()
    except Exception:
        pass
    try:
        from decimal import Decimal

        if isinstance(o, Decimal):
            return float(o)
    except Exception:
        pass
    if isinstance(o, (bytes, bytearray, memoryview)):
        return None
    return str(o)


class MemoryCache(Cache):
    """Simple in-process TTL + LRU cache.

    Values are JSON-serialized to ensure they're reasonably serializable and to
    avoid accidental retention of non-serializable objects.
    """

    def __init__(self, *, max_entries: int = 2048):
        self._max = max_entries
        # key -> (expires_at_epoch, json_str)
        self._data: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def get(self, key: str) -> Any | None:
        now = time.time()
        item = self._data.get(key)
        if not item:
            return None
        exp, js = item
        if exp < now:
            self._data.pop(key, None)
            return None
        # Touch for LRU.
        self._data.move_to_end(key, last=True)
        return json.loads(js)

    def set(self, key: str, value: Any, *, ttl_s: int) -> None:
        exp = time.time() + max(1, int(ttl_s))
        js = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_json_default)
        self._data[key] = (exp, js)
        self._data.move_to_end(key, last=True)
        self._evict()

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

    def clear(self) -> None:
        self._data.clear()

    def _evict(self) -> None:
        # Remove expired first, then LRU.
        now = time.time()
        expired = [k for k, (exp, _js) in self._data.items() if exp < now]
        for k in expired:
            self._data.pop(k, None)
        while len(self._data) > self._max:
            self._data.popitem(last=False)
