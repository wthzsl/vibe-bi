"""进程内 TTL 缓存：按编译后 SQL + 参数的 hash 缓存查询结果。

行级过滤已在编译阶段注入，因此 cache key 天然包含用户权限维度，不会跨权限泄漏。
"""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    def __init__(self, max_items: int = 2048) -> None:
        self._max_items = max_items
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    @staticmethod
    def make_key(sql: str, params: tuple) -> str:
        payload = sql + "|" + "|".join(str(p) for p in params)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires_at, value = item
        if time.monotonic() > expires_at:
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        if len(self._data) >= self._max_items:
            self._data.popitem(last=False)
        self._data[key] = (time.monotonic() + ttl_seconds, value)

    def clear(self) -> None:
        self._data.clear()
