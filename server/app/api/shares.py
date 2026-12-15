"""分享链接（免登录只读）：给帆软报表目录等外部系统挂外部链接用。

链接形如 `<门户地址>/s/<token>`，打开即渲染当前上线版本的页面，不需要登录平台。
权限口径：**只有开发者（及管理员）能生成链接，其权限即全部数据**，链接查看者与生成人同权；
行级过滤只作用于平台内查看者（按报表声明的用户属性）。链接到期自动失效，页面不提供导出。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.query import QueryRequest, QueryResponse, get_dashboard_store, run_query_core
from app.core.db import get_db
from app.models import Dashboard, ReportEvent, Share, User
from app.services import dashboard_service as svc
from app.services.dashboard_store import DashboardStore
from app.services.gateway import QueryExecutor, get_gateway

router = APIRouter(prefix="/api/shares", tags=["shares"])


class SharePayload(BaseModel):
    """分享页渲染所需的自包含资产（不含任何登录态）。"""

    model_config = ConfigDict(extra="forbid")

    report_key: str
    name: str
    entry: str
    html: str
    manifest: dict
    expires_at: str | None = None


def expired(expires_at: datetime | None) -> bool:
    """SQLite 读回来的是 naive datetime（按 UTC 存），比较前统一口径。"""
    if expires_at is None:
        return False
    if expires_at.tzinfo is None:
        return expires_at < datetime.now(UTC).replace(tzinfo=None)
    return expires_at < datetime.now(UTC)


async def _load(db: AsyncSession, token: str) -> tuple[Share, Dashboard]:
    share = await db.scalar(select(Share).where(Share.token == token))
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="分享链接无效")
    if expired(share.expires_at):
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="分享链接已过期")
    dashboard = await db.get(Dashboard, share.dashboard_id)
    # 下线/删除的报表即使链接没过期也不再对外可见
    if dashboard is None or dashboard.status != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表已下线或已删除")
    return share, dashboard


async def _share_user(db: AsyncSession, share: Share) -> User:
    user = await db.get(User, share.created_by) if share.created_by is not None else None
    if user is None or user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="分享链接已失效")
    return user


@router.get("/{token}", response_model=SharePayload)
async def get_share(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> SharePayload:
    """取分享页资产：当前上线版本的 HTML + manifest；报表下线或没有版本一律 404。"""
    share, dashboard = await _load(db, token)
    version = await svc.current_version(db, dashboard)
    if version is None or not version.asset_html:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该报表还没有保存版本")

    # 分享页打开计入报表累计访问数（不记明细）
    dashboard.view_count = (dashboard.view_count or 0) + 1
    # 分享页没有登录身份，使用记录里只记来源为 share
    db.add(
        ReportEvent(
            user_id=None, report_key=dashboard.report_key, event_type="open", source="share"
        )
    )
    await db.commit()

    manifest = json.loads(version.config_json)
    return SharePayload(
        report_key=dashboard.report_key,
        name=dashboard.name,
        entry=manifest.get("entry", "index.html"),
        html=version.asset_html,
        manifest=manifest,
        expires_at=svc.iso(share.expires_at),
    )


@router.post("/{token}/query", response_model=QueryResponse)
async def query_by_share(
    token: str,
    payload: QueryRequest,
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
    store: DashboardStore = Depends(get_dashboard_store),
) -> QueryResponse:
    """分享页取数：报表只能是被分享的那一份，权限按链接创建人计算。"""
    share, dashboard = await _load(db, token)
    if payload.report_id != dashboard.report_key:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="分享链接与报表不匹配")
    user = await _share_user(db, share)
    # 只有开发者能生成链接，开发者权限即全部数据：行级过滤对分享页不生效
    return await run_query_core(payload, user, db, gateway, store, bypass_row_filters=True)
