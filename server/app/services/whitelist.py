"""表白名单加载：来自 dbt_connector 产物 reports/metadata/whitelist.json，按文件 mtime 热加载。"""

from __future__ import annotations

import json
from pathlib import Path

from app.core.config import get_settings

_cache: dict[str, tuple[float, dict]] = {}


def get_whitelist() -> dict:
    path = Path(get_settings().whitelist_path)
    if not path.exists():
        raise FileNotFoundError(f"白名单不存在: {path}，请先执行 dbt_connector index 生成")
    mtime = path.stat().st_mtime
    cached = _cache.get(str(path))
    if cached and cached[0] == mtime:
        return cached[1]
    data = json.loads(path.read_text(encoding="utf-8"))
    _cache[str(path)] = (mtime, data)
    return data


def clear_cache() -> None:
    _cache.clear()
