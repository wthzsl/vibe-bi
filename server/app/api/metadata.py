"""元数据 API：表白名单 / 表结构清单 / 服务端刷新。

dbt 项目访问权收在平台：开发者通过本接口取元数据开发看板，
本地不需要 dbt 环境。刷新由 admin 触发，平台机执行 dbt_connector index。
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import require_roles
from app.core.config import get_settings
from app.services.whitelist import clear_cache, get_whitelist

router = APIRouter(prefix="/api/metadata", tags=["metadata"])

developer_only = require_roles("developer", "admin")
admin_only = require_roles("admin")


@router.get("/whitelist")
async def get_whitelist_api(
    whitelist: dict = Depends(get_whitelist), _: None = Depends(developer_only)
) -> dict:
    """返回模型白名单（dbt 元数据），开发看板时校验取数范围用。"""
    return whitelist


@router.get("/models")
async def get_models_api(_: None = Depends(developer_only)) -> dict:
    """返回表结构清单（模型 / 字段 / 口径说明），AI 生成 SQL 与样例数据用。"""
    path = Path(get_settings().models_path)
    if not path.exists():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"表结构清单不存在: {path}"
        )
    return json.loads(path.read_text(encoding="utf-8"))


@router.post("/refresh")
def refresh_metadata(_: None = Depends(admin_only)) -> dict:
    """admin 触发：平台机重新解析 dbt manifest，生成 models/whitelist/diff。"""
    from dbt_connector.cli import run_index

    settings = get_settings()
    out_dir = Path(settings.whitelist_path).parent
    tags = [t.strip() for t in settings.dbt_index_tags.split(",") if t.strip()]
    try:
        summary = run_index(Path(settings.dbt_project_path), tags, out_dir)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    clear_cache()
    return summary
