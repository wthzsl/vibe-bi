"""由模型元数据生成三件产物：AI 索引 models.json、白名单 whitelist.json、变更 diff。

- models.json：给 AI 读的紧凑索引（模型、描述、列、列口径）
- whitelist.json：给平台网关做 SQL 表/列硬校验
- diff：新旧白名单对比，用于模型变更影响面提示
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from dbt_connector.parser import ModelMeta


def _now_iso() -> str:
    return datetime.now(UTC).astimezone().isoformat(timespec="seconds")


def build_models_index(models: list[ModelMeta], source: str = "") -> dict:
    """AI 可读索引：模型全名 → 描述、tags、列与列口径。"""
    return {
        "generated_at": _now_iso(),
        "source": source,
        "model_count": len(models),
        "models": {
            m.table_name: {
                "description": m.description,
                "tags": m.tags,
                "columns": {c.name: c.description for c in m.columns},
            }
            for m in models
        },
    }


def build_whitelist(models: list[ModelMeta]) -> dict:
    """表/列白名单：表全名 → 列名列表，内容 hash 作为版本。"""
    tables = {m.table_name: [c.name for c in m.columns] for m in models}
    payload = json.dumps(tables, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return {
        "version": digest,
        "generated_at": _now_iso(),
        "table_count": len(tables),
        "tables": tables,
    }


def diff_whitelists(old: dict | None, new: dict) -> dict:
    """对比新旧白名单，输出新增/删除的表与列变更。old 为空视为全新生成。"""
    old_tables: dict[str, list[str]] = (old or {}).get("tables", {})
    new_tables: dict[str, list[str]] = new.get("tables", {})

    added = sorted(set(new_tables) - set(old_tables))
    removed = sorted(set(old_tables) - set(new_tables))

    columns_changed: dict[str, dict[str, list[str]]] = {}
    for table in sorted(set(old_tables) & set(new_tables)):
        old_cols, new_cols = set(old_tables[table]), set(new_tables[table])
        added_cols = sorted(new_cols - old_cols)
        removed_cols = sorted(old_cols - new_cols)
        if added_cols or removed_cols:
            columns_changed[table] = {"added": added_cols, "removed": removed_cols}

    return {
        "generated_at": _now_iso(),
        "tables_added": added,
        "tables_removed": removed,
        "columns_changed": columns_changed,
        "has_changes": bool(added or removed or columns_changed),
    }
