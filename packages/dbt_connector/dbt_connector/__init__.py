"""dbt 连接器：dbt 项目 → 标准化元数据（AI 索引 / 白名单 / diff）。"""

from dbt_connector.indexer import (
    build_models_index,
    build_whitelist,
    diff_whitelists,
)
from dbt_connector.parser import ColumnMeta, ModelMeta, parse_manifest

__all__ = [
    "ColumnMeta",
    "ModelMeta",
    "parse_manifest",
    "build_models_index",
    "build_whitelist",
    "diff_whitelists",
]
