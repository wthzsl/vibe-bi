"""分享链接（免登录只读）：给帆软报表目录等外部系统挂外部链接用。

链接形如 `<门户地址>/s/<token>`，打开即渲染发布版页面，不需要登录平台。
权限口径：**取数按生成链接的那个人的行级权限执行**，所以拿到链接的人看到的是同一份
数据；链接到期自动失效，页面不提供导出。真实数据按个人权限看，仍请登录平台。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes
from app.api.query import QueryRequest, QueryResponse, get_dashboard_store, run_query_core
from app.core.db import get_db
from app.models import AuditLog, Dashboard, Share, ShareVisit, User, UserAttribute
from app.schemas.dashboard import ShareItem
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


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


@router.get("", response_model=list[ShareItem])
async def list_shares(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ShareItem]:
    """集中查看分享链接：开发者只看自己生成的，admin 看全部。"""
    roles = await get_user_role_codes(db, user.id)
    stmt = select(Share, Dashboard).join(Dashboard, Dashboard.id == Share.dashboard_id)
    if "admin" not in roles:
        stmt = stmt.where(Share.created_by == user.id)
    rows = (await db.execute(stmt.order_by(Share.id.desc()))).all()

    stats = {
        share_id: (count, last)
        for share_id, count, last in (
            await db.execute(
                select(
                    ShareVisit.share_id,
                    func.count(ShareVisit.id),
                    func.max(ShareVisit.visited_at),
                ).group_by(ShareVisit.share_id)
            )
        ).all()
    }
    creator_ids = {share.created_by for share, _ in rows if share.created_by is not None}
    names: dict[int, str] = {}
    scopes: dict[int, str] = {}
    if creator_ids:
        names = dict(
            (await db.execute(select(User.id, User.name).where(User.id.in_(creator_ids)))).all()
        )
        scopes = dict(
            (
                await db.execute(
                    select(UserAttribute.user_id, UserAttribute.attr_value).where(
                        UserAttribute.user_id.in_(creator_ids),
                        UserAttribute.attr_key == "org_code",
                    )
                )
            ).all()
        )

    items: list[ShareItem] = []
    for share, dashboard in rows:
        count, last = stats.get(share.id, (0, None))
        if dashboard.status != "active":
            share_status = "offline"
        elif expired(share.expires_at):
            share_status = "expired"
        else:
            share_status = "active"
        items.append(
            ShareItem(
                id=share.id,
                token=share.token,
                report_key=dashboard.report_key,
                report_name=dashboard.name,
                created_by=share.created_by,
                created_by_name=names.get(share.created_by) if share.created_by else None,
                creator_scope=scopes.get(share.created_by) if share.created_by else None,
                expires_at=svc.iso(share.expires_at),
                created_at=svc.iso(share.created_at),
                status=share_status,
                visit_count=count,
                last_visited_at=svc.iso(last),
            )
        )
    return items


@router.delete("/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share(
    share_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """单独撤销一条分享链接：生成人本人或 admin；撤销后打开即 404。"""
    share = await db.get(Share, share_id)
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="分享链接不存在")
    roles = await get_user_role_codes(db, user.id)
    if "admin" not in roles and share.created_by != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只能撤销自己生成的链接")

    # SQLite 测试库未必开外键级联，访问记录显式清掉
    await db.execute(ShareVisit.__table__.delete().where(ShareVisit.share_id == share_id))
    await db.delete(share)
    db.add(
        AuditLog(
            user_id=user.id,
            action="share.revoke",
            target=str(share_id),
            detail=share.token[:8],
        )
    )
    await db.commit()


@router.get("/{token}", response_model=SharePayload)
async def get_share(
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> SharePayload:
    """取分享页资产：发布版 HTML + manifest；报表下线或未发布一律 404。"""
    share, dashboard = await _load(db, token)
    version = await svc.current_version(db, dashboard)
    if version is None or not version.asset_html:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该报表尚未发布可用页面")

    db.add(
        ShareVisit(
            share_id=share.id,
            ip=_client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:256] or None,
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
    return await run_query_core(payload, user, db, gateway, store)
