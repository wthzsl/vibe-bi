"""解析 dbt manifest.json（及可选 catalog.json），产出结构化模型元数据。

只做只读解析：不执行 dbt 命令、不连接数仓。manifest 由 dbt parse/run 生成。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ColumnMeta:
    name: str
    description: str = ""
    data_type: str | None = None


@dataclass
class ModelMeta:
    unique_id: str
    name: str
    database: str
    schema: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    columns: list[ColumnMeta] = field(default_factory=list)

    @property
    def table_name(self) -> str:
        """Doris MySQL 协议下的表全名：schema.name（Doris 中 schema 即 database）。"""
        return f"{self.schema}.{self.name}"


def load_manifest(manifest_path: Path) -> dict:
    with manifest_path.open(encoding="utf-8") as f:
        return json.load(f)


def _load_catalog_types(catalog_path: Path | None) -> dict[str, dict[str, str]]:
    """读取 catalog.json 的列类型（manifest 的 columns 通常不含 data_type）。"""
    if not catalog_path or not catalog_path.exists():
        return {}
    with catalog_path.open(encoding="utf-8") as f:
        catalog = json.load(f)
    types: dict[str, dict[str, str]] = {}
    for uid, node in catalog.get("nodes", {}).items():
        types[uid] = {
            col_name: (col_meta.get("type") or "")
            for col_name, col_meta in node.get("columns", {}).items()
        }
    return types


def parse_manifest(
    manifest_path: Path,
    allowed_tags: list[str] | None = None,
    catalog_path: Path | None = None,
) -> list[ModelMeta]:
    """解析 manifest，返回启用且命中标签过滤的模型列表。

    allowed_tags 为空或 None 时返回全部启用模型；否则要求模型 tags 与之一有交集。
    """
    manifest = load_manifest(manifest_path)
    catalog_types = _load_catalog_types(catalog_path)
    allowed = set(allowed_tags or [])

    models: list[ModelMeta] = []
    for unique_id, node in manifest.get("nodes", {}).items():
        if node.get("resource_type") != "model":
            continue
        if not node.get("config", {}).get("enabled", True):
            continue

        tags = node.get("tags") or []
        if allowed and not (set(tags) & allowed):
            continue

        col_types = catalog_types.get(unique_id, {})
        columns = [
            ColumnMeta(
                name=col_name,
                description=(col_meta.get("description") or "").strip(),
                data_type=col_types.get(col_name) or col_meta.get("data_type"),
            )
            for col_name, col_meta in (node.get("columns") or {}).items()
        ]

        models.append(
            ModelMeta(
                unique_id=unique_id,
                name=node["name"],
                database=node.get("database") or "",
                schema=node.get("schema") or "",
                description=(node.get("description") or "").strip(),
                tags=list(tags),
                columns=columns,
            )
        )

    return sorted(models, key=lambda m: m.table_name)
