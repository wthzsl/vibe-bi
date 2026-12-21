"""报表资产 API：HTML 资产上传（版本快照）、当前版本取用、按 id 回源 HTML。

manifest（queries/row_filters/models/export）仍走 dashboards 的保存链路；
本模块只负责自包含 HTML 资产的存储与取用，权限判定复用 dashboard_service。
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes, require_roles
from app.core.db import get_db
from app.models import AuditLog, Dashboard, ReportEvent, User
from app.schemas.dashboard import DashboardConfig
from app.services import dashboard_service as svc
from app.services.scanner import scan_asset_html

router = APIRouter(prefix="/api/dashboards", tags=["assets"])

author_only = require_roles("developer", "admin")


class AssetUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest: DashboardConfig
    html: str = Field(min_length=1, max_length=400000)
    note: str | None = Field(default=None, max_length=255)


async def _get_owned_editable(db: AsyncSession, report_key: str, user: User) -> Dashboard:
    dashboard = await db.scalar(select(Dashboard).where(Dashboard.report_key == report_key))
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在")
    roles = await get_user_role_codes(db, user.id)
    try:
        svc.ensure_can_edit(dashboard, user, roles)
    except svc.DashboardPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    return dashboard


@router.put("/{report_key}/asset", response_model=dict)
async def upload_asset(
    report_key: str,
    payload: AssetUpload,
    user: User = Depends(author_only),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """上传 HTML 资产：校验 manifest + 静态扫描页面，通过则保存新版本（状态不变，已上线立即生效）。"""
    dashboard = await _get_owned_editable(db, report_key, user)

    try:
        svc.validate_config(payload.manifest)
        roles = await get_user_role_codes(db, user.id)
        await svc.validate_config_connections(db, payload.manifest)
        await svc.validate_config_scope(db, payload.manifest, user, roles)
    except svc.DashboardConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    violations = scan_asset_html(payload.html)
    if violations:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="；".join(violations),
        )

    try:
        version = await svc.create_version(
            db, dashboard, payload.manifest, user, payload.note, asset_html=payload.html
        )
    except svc.DashboardNameConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    db.add(
        AuditLog(
            user_id=user.id,
            action="asset.save_version",
            target=report_key,
            detail=f"version={version.version}",
        )
    )
    await db.commit()

    return {"report_key": report_key, "version": version.version, "note": version.note}


@router.get("/{report_key}/asset", response_model=dict)
async def get_asset(
    report_key: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """取资产：返回当前保存版本；业务用户只有报表已上线才能取到。"""
    dashboard = await db.scalar(select(Dashboard).where(Dashboard.report_key == report_key))
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在")
    roles = await get_user_role_codes(db, user.id)
    if not await svc.can_view(db, dashboard, user, roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该报表")

    version = await svc.current_version(db, dashboard)
    if version is None or not version.asset_html:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该报表还没有保存版本")

    # 门户打开报表的实际入口，计一条使用记录
    db.add(ReportEvent(user_id=user.id, report_key=report_key, event_type="open", source="portal"))
    await db.commit()

    manifest = json.loads(version.config_json)
    return {
        "report_key": report_key,
        "entry": manifest.get("entry", "index.html"),
        "html": version.asset_html,
        "manifest": manifest,
    }


@router.get("/{report_key}/asset/raw")
async def get_asset_raw(
    report_key: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """按 id 直接回源当前版本 HTML（demo 托管入口，不含 CSP 头）。"""
    dashboard = await db.scalar(select(Dashboard).where(Dashboard.report_key == report_key))
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在")
    roles = await get_user_role_codes(db, user.id)
    if not await svc.can_view(db, dashboard, user, roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该报表")

    version = await svc.current_version(db, dashboard)
    if version is None or not version.asset_html:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该报表还没有保存版本")

    return Response(content=version.asset_html, media_type="text/html; charset=utf-8")
