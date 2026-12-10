"""报表资产 API：创建、保存版本、发布、回滚、可见范围、分享链接。

权限模型：
- 创建 / 保存 / 发布 / 回滚 / 改状态：author（owner）或 admin
- 查看：admin / owner / developer（已发布）/ 授权用户（已发布 + 可见范围）
- 已发布 = status=active 且 current_version_id 非空；新建后未发布前指针为空，对外隐身
- 归档（软删除）后：除 admin / owner 外一律不可见，也不出现在目录默认列表
- 分享：生成免登录只读链接（/s/<token>），只有已上线报表能生成；生成人限开发者/管理员，
  权限即全部数据，链接查看者与生成人同权，不套行级过滤，不提供导出
"""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes, require_roles
from app.core.config import get_settings
from app.core.db import get_db
from app.models import AuditLog, Dashboard, DashboardVersion, Share, User
from app.schemas.dashboard import (
    DashboardConfig,
    DashboardCreate,
    DashboardDetail,
    DashboardSummary,
    DashboardUpdate,
    PublishRequest,
    RollbackRequest,
    ShareRequest,
    ShareResponse,
    StatusRequest,
    VersionItem,
    VisibilityRequest,
)
from app.services import dashboard_service as svc

router = APIRouter(prefix="/api/dashboards", tags=["dashboards"])

author_only = require_roles("developer", "admin")


async def _get_or_404(db: AsyncSession, report_key: str) -> Dashboard:
    dashboard = await db.scalar(select(Dashboard).where(Dashboard.report_key == report_key))
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在")
    return dashboard


async def _get_owned(db: AsyncSession, report_key: str, user: User) -> tuple[Dashboard, set[str]]:
    dashboard = await _get_or_404(db, report_key)
    roles = await get_user_role_codes(db, user.id)
    try:
        svc.ensure_can_edit(dashboard, user, roles)
    except svc.DashboardPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    return dashboard, roles


def _version_item(version: DashboardVersion | None, current_id: int | None) -> VersionItem | None:
    if version is None:
        return None
    return VersionItem(
        id=version.id,
        version=version.version,
        note=version.note,
        created_by=version.created_by,
        created_at=svc.iso(version.created_at),
        is_current=version.id == current_id,
    )


def _validate(config: DashboardConfig) -> None:
    try:
        svc.validate_config(config)
    except svc.DashboardConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None


@router.post("", response_model=DashboardDetail, status_code=status.HTTP_201_CREATED)
async def create_dashboard(
    payload: DashboardCreate,
    user: User = Depends(author_only),
    db: AsyncSession = Depends(get_db),
) -> DashboardDetail:
    """新建报表：可选写入 v1 快照，状态 active + 指针为空（未发布，对外隐身）。"""
    exists = await db.scalar(select(Dashboard).where(Dashboard.report_key == payload.report_key))
    if exists is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="report_key 已存在")

    if payload.config is not None:
        _validate(payload.config)

    dashboard = Dashboard(
        report_key=payload.report_key,
        name=payload.name,
        folder_id=payload.folder_id,
        owner_id=user.id,
        status="active",
    )
    db.add(dashboard)
    await db.flush()

    if payload.config is not None:
        # 仅追加 v1 快照，不移动指针：指针仅由 publish/rollback 推进，确保未发布前对 viewer 隐身
        await svc.create_version(db, dashboard, payload.config, user, "init")

    db.add(
        AuditLog(
            user_id=user.id,
            action="dashboard.create",
            target=payload.report_key,
            detail=json.dumps({"name": payload.name}, ensure_ascii=False),
        )
    )
    await db.commit()

    return DashboardDetail(
        report_key=dashboard.report_key,
        name=dashboard.name,
        status=dashboard.status,
        visibility_scope=dashboard.visibility_scope,
        visibility=VisibilityRequest(scope="all"),
        owner_id=dashboard.owner_id,
        current_version=_version_item(
            await svc.current_version(db, dashboard), dashboard.current_version_id
        ),
        config=payload.config.model_dump(mode="json") if payload.config else None,
    )


@router.get("", response_model=list[DashboardSummary])
async def list_dashboards(
    include_archived: bool = Query(
        False, description="只要已归档（软删除）报表，用于捞回误删的报表"
    ),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DashboardSummary]:
    """列出当前用户可见的报表；默认不列已归档，带参数时只列已归档。"""
    roles = await get_user_role_codes(db, user.id)
    dashboards = (await db.scalars(select(Dashboard).order_by(Dashboard.id))).all()
    # 目录卡片要显示负责人姓名，一次取出全部用户避免逐条查询
    owner_names = dict((await db.execute(select(User.id, User.name))).all())
    items: list[DashboardSummary] = []
    for dashboard in dashboards:
        # 默认列表藏掉归档；带 include_archived 时只看归档（便于捞回误删的报表）
        if include_archived:
            if dashboard.status != "archived":
                continue
        elif dashboard.status == "archived":
            continue
        if not await svc.can_view(db, dashboard, user, roles):
            continue
        version = await svc.current_version(db, dashboard)
        items.append(
            DashboardSummary(
                report_key=dashboard.report_key,
                name=dashboard.name,
                status=dashboard.status,
                owner_id=dashboard.owner_id,
                owner_name=owner_names.get(dashboard.owner_id),
                visibility_scope=dashboard.visibility_scope,
                current_version=version.version if version else None,
                updated_at=svc.iso(dashboard.updated_at),
            )
        )
    return items


@router.get("/{report_key}", response_model=DashboardDetail)
async def get_dashboard(
    report_key: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardDetail:
    dashboard = await _get_or_404(db, report_key)
    roles = await get_user_role_codes(db, user.id)
    if not await svc.can_view(db, dashboard, user, roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该报表")

    # 打开报表计入累计访问数（分享页打开同样计入，只留总数）
    dashboard.view_count = (dashboard.view_count or 0) + 1
    await db.commit()

    version = await svc.current_version(db, dashboard)
    # owner/admin 预览未发布报表时，指针为空则 fallback 到最新版本（草稿预览）；
    # current_version 字段仍反映指针真实状态（None），避免误导前端认为已发布
    preview_version = version
    if preview_version is None and ("admin" in roles or dashboard.owner_id == user.id):
        preview_version = await svc.latest_version(db, dashboard.id)
    visibility = await svc.visibility_payload(db, dashboard)
    return DashboardDetail(
        report_key=dashboard.report_key,
        name=dashboard.name,
        status=dashboard.status,
        visibility_scope=dashboard.visibility_scope,
        visibility=VisibilityRequest(**visibility),
        owner_id=dashboard.owner_id,
        current_version=_version_item(version, dashboard.current_version_id),
        config=json.loads(preview_version.config_json) if preview_version else None,
    )


@router.put("/{report_key}", response_model=DashboardDetail)
async def save_dashboard(
    report_key: str,
    payload: DashboardUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardDetail:
    """保存：追加新版本快照，不自动发布（指针仍指向线上版本）。"""
    dashboard, _ = await _get_owned(db, report_key, user)
    _validate(payload.config)

    version = await svc.create_version(db, dashboard, payload.config, user, payload.note)
    dashboard.name = payload.config.name
    db.add(
        AuditLog(
            user_id=user.id,
            action="dashboard.save_version",
            target=report_key,
            detail=f"version={version.version}",
        )
    )
    await db.commit()

    return DashboardDetail(
        report_key=dashboard.report_key,
        name=dashboard.name,
        status=dashboard.status,
        visibility_scope=dashboard.visibility_scope,
        visibility=VisibilityRequest(**(await svc.visibility_payload(db, dashboard))),
        owner_id=dashboard.owner_id,
        current_version=_version_item(
            await svc.current_version(db, dashboard), dashboard.current_version_id
        ),
        config=payload.config.model_dump(mode="json"),
    )


@router.get("/{report_key}/versions", response_model=list[VersionItem])
async def list_versions(
    report_key: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[VersionItem]:
    dashboard, _ = await _get_owned(db, report_key, user)
    rows = await db.scalars(
        select(DashboardVersion)
        .where(DashboardVersion.dashboard_id == dashboard.id)
        .order_by(DashboardVersion.version.desc())
    )
    return [
        _version_item(version, dashboard.current_version_id)
        for version in rows.all()
        if version is not None
    ]


async def _resolve_version(
    db: AsyncSession, dashboard: Dashboard, version_id: int | None
) -> DashboardVersion:
    version = (
        await db.get(DashboardVersion, version_id)
        if version_id is not None
        else await svc.latest_version(db, dashboard.id)
    )
    if version is None or version.dashboard_id != dashboard.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="版本不存在")
    return version


@router.post("/{report_key}/publish", response_model=DashboardDetail)
async def publish_dashboard(
    report_key: str,
    payload: PublishRequest,
    user: User = Depends(author_only),
    db: AsyncSession = Depends(get_db),
) -> DashboardDetail:
    """发布（自审直发）：默认发布最新版本，只移动 current_version 指针。"""
    dashboard, _ = await _get_owned(db, report_key, user)
    version = await _resolve_version(db, dashboard, payload.version_id)
    await svc.publish_version(db, dashboard, version, user)

    return DashboardDetail(
        report_key=dashboard.report_key,
        name=dashboard.name,
        status=dashboard.status,
        visibility_scope=dashboard.visibility_scope,
        visibility=VisibilityRequest(**(await svc.visibility_payload(db, dashboard))),
        owner_id=dashboard.owner_id,
        current_version=_version_item(version, dashboard.current_version_id),
        config=json.loads(version.config_json),
    )


@router.post("/{report_key}/rollback", response_model=DashboardDetail)
async def rollback_dashboard(
    report_key: str,
    payload: RollbackRequest,
    user: User = Depends(author_only),
    db: AsyncSession = Depends(get_db),
) -> DashboardDetail:
    """回滚：把目标版本复制成新版本再发布，历史链保持只追加。"""
    dashboard, _ = await _get_owned(db, report_key, user)
    target = await _resolve_version(db, dashboard, payload.version_id)

    config = DashboardConfig.model_validate(json.loads(target.config_json))
    note = payload.note or f"rollback to v{target.version}"
    version = await svc.create_version(
        db, dashboard, config, user, note, asset_html=target.asset_html
    )
    await svc.publish_version(db, dashboard, version, user, action="dashboard.rollback")

    return DashboardDetail(
        report_key=dashboard.report_key,
        name=dashboard.name,
        status=dashboard.status,
        visibility_scope=dashboard.visibility_scope,
        visibility=VisibilityRequest(**(await svc.visibility_payload(db, dashboard))),
        owner_id=dashboard.owner_id,
        current_version=_version_item(version, dashboard.current_version_id),
        config=config.model_dump(mode="json"),
    )


@router.patch("/{report_key}/status", response_model=DashboardDetail)
async def update_status(
    report_key: str,
    payload: StatusRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardDetail:
    """改状态：归档（软删除）/ 退回草稿 / 重新上架，仅作者本人或 admin。"""
    dashboard, _ = await _get_owned(db, report_key, user)
    try:
        await svc.set_status(db, dashboard, payload.status, user, payload.note)
    except svc.DashboardConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    version = await svc.current_version(db, dashboard)
    return DashboardDetail(
        report_key=dashboard.report_key,
        name=dashboard.name,
        status=dashboard.status,
        visibility_scope=dashboard.visibility_scope,
        visibility=VisibilityRequest(**(await svc.visibility_payload(db, dashboard))),
        owner_id=dashboard.owner_id,
        current_version=_version_item(version, dashboard.current_version_id),
        config=json.loads(version.config_json) if version else None,
    )


@router.put("/{report_key}/visibility", response_model=DashboardDetail)
async def update_visibility(
    report_key: str,
    payload: VisibilityRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardDetail:
    """设置可见范围；scope=all 对所有登录用户开放。"""
    dashboard, _ = await _get_owned(db, report_key, user)
    await svc.replace_visibility(db, dashboard, payload.scope, payload.targets, user)

    version = await svc.current_version(db, dashboard)
    return DashboardDetail(
        report_key=dashboard.report_key,
        name=dashboard.name,
        status=dashboard.status,
        visibility_scope=dashboard.visibility_scope,
        visibility=payload,
        owner_id=dashboard.owner_id,
        current_version=_version_item(version, dashboard.current_version_id),
        config=json.loads(version.config_json) if version else None,
    )


async def _current_share(db: AsyncSession, dashboard: Dashboard) -> Share | None:
    """报表当前可用的分享链接：每份报表最多一条，过期的直接视为不存在。"""
    now = datetime.now(UTC).replace(tzinfo=None)
    return await db.scalar(
        select(Share)
        .where(
            Share.dashboard_id == dashboard.id,
            or_(Share.expires_at.is_(None), Share.expires_at > now),
        )
        .order_by(Share.id.desc())
    )


def _share_url(token: str) -> str | None:
    """对外分享链接：门户与分享页分端口部署时，以 SHARE_BASE_URL 为准。"""
    base = get_settings().share_base_url.strip().rstrip("/")
    return f"{base}/s/{token}" if base else None


@router.get("/{report_key}/share", response_model=ShareResponse | None)
async def get_share_link(
    report_key: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ShareResponse | None:
    """当前有效分享链接；没有（或已过期）返回 null，前端据此决定显示链接还是生成表单。"""
    dashboard, _ = await _get_owned(db, report_key, user)
    share = await _current_share(db, dashboard)
    if share is None:
        return None
    return ShareResponse(
        token=share.token,
        mode=share.mode,
        expires_at=svc.iso(share.expires_at),
        view_count=dashboard.view_count or 0,
        url=_share_url(share.token),
    )


@router.post("/{report_key}/share", response_model=ShareResponse)
async def save_share(
    report_key: str,
    payload: ShareRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ShareResponse:
    """生成或更新免登录只读链接（给帆软报表目录等外部系统挂外部链接）。

    每份报表只保留一条：已有有效链接时原地改有效期，没有才新建；过期的视为没有。
    """
    dashboard, _ = await _get_owned(db, report_key, user)
    if dashboard.status != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="报表已下线，无法生成分享链接"
        )
    version = await svc.current_version(db, dashboard)
    if version is None or not version.asset_html:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="报表尚未发布，无法生成分享链接"
        )

    # 存储层是 naive DateTime（SQLite 读不回来带时区后缀的字符串），统一存 UTC 去掉时区
    expires_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=payload.expires_in_hours)
    share = await _current_share(db, dashboard)
    action = "dashboard.share" if share is None else "dashboard.share.update"
    if share is None:
        share = Share(
            dashboard_id=dashboard.id,
            token=secrets.token_urlsafe(24),
            mode="link",
            expires_at=expires_at,
            created_by=user.id,
        )
        db.add(share)
    else:
        share.expires_at = expires_at
    db.add(
        AuditLog(
            user_id=user.id,
            action=action,
            target=report_key,
            detail=f"mode={payload.mode},hours={payload.expires_in_hours}",
        )
    )
    await db.commit()

    return ShareResponse(
        token=share.token,
        mode=share.mode,
        expires_at=svc.iso(share.expires_at),
        view_count=dashboard.view_count or 0,
        url=_share_url(share.token),
    )


@router.delete("/{report_key}/share", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share(
    report_key: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """撤销当前有效分享链接：作者或 admin；撤销后打开即 404，链接失效。"""
    dashboard, _ = await _get_owned(db, report_key, user)
    share = await _current_share(db, dashboard)
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="当前没有分享链接")
    token_head = share.token[:8]
    await db.delete(share)
    db.add(
        AuditLog(
            user_id=user.id,
            action="dashboard.share.revoke",
            target=report_key,
            detail=token_head,
        )
    )
    await db.commit()
