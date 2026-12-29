"""性能管理 API（仅 admin）：全局默认查询超时 + 报表单独查询超时。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.db import get_db
from app.models import AuditLog, Dashboard, User
from app.services import performance
from app.services.performance import MAX_QUERY_TIMEOUT_SECONDS, MIN_QUERY_TIMEOUT_SECONDS

router = APIRouter(prefix="/api/admin/performance", tags=["performance"])

admin_only = require_roles("admin")


class ReportTimeoutItem(BaseModel):
    report_key: str
    name: str
    status: str
    query_timeout_seconds: int | None = None


class PerformanceOverview(BaseModel):
    default_query_timeout_seconds: int
    min_query_timeout_seconds: int
    max_query_timeout_seconds: int
    reports: list[ReportTimeoutItem]


class DefaultTimeoutUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query_timeout_seconds: int = Field(ge=MIN_QUERY_TIMEOUT_SECONDS, le=MAX_QUERY_TIMEOUT_SECONDS)


class ReportTimeoutUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query_timeout_seconds: int | None = Field(
        default=None, ge=MIN_QUERY_TIMEOUT_SECONDS, le=MAX_QUERY_TIMEOUT_SECONDS
    )


def _report_item(row: Dashboard) -> ReportTimeoutItem:
    return ReportTimeoutItem(
        report_key=row.report_key,
        name=row.name,
        status=row.status,
        query_timeout_seconds=row.query_timeout_seconds,
    )


@router.get("", response_model=PerformanceOverview)
async def get_overview(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> PerformanceOverview:
    """性能管理总览：全局默认超时 + 未归档报表清单及其单独超时设置。"""
    default_timeout = await performance.get_default_query_timeout(db)
    rows = (
        await db.scalars(
            select(Dashboard)
            .where(Dashboard.status != "archived")
            .order_by(Dashboard.name, Dashboard.id)
        )
    ).all()
    return PerformanceOverview(
        default_query_timeout_seconds=default_timeout,
        min_query_timeout_seconds=MIN_QUERY_TIMEOUT_SECONDS,
        max_query_timeout_seconds=MAX_QUERY_TIMEOUT_SECONDS,
        reports=[_report_item(row) for row in rows],
    )


@router.put("/default")
async def update_default_timeout(
    payload: DefaultTimeoutUpdate,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """修改全局默认查询超时：未单独设置的报表都用它。"""
    await performance.set_default_query_timeout(db, payload.query_timeout_seconds)
    db.add(
        AuditLog(
            user_id=operator.id,
            action="performance.update_default",
            target="query_timeout",
            detail=str(payload.query_timeout_seconds),
        )
    )
    await db.commit()
    return {"default_query_timeout_seconds": payload.query_timeout_seconds}


@router.put("/reports/{report_key}", response_model=ReportTimeoutItem)
async def update_report_timeout(
    report_key: str,
    payload: ReportTimeoutUpdate,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> ReportTimeoutItem:
    """设置或清除单个报表的查询超时（空表示恢复跟随默认）。"""
    dashboard = await db.scalar(select(Dashboard).where(Dashboard.report_key == report_key))
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在")
    dashboard.query_timeout_seconds = payload.query_timeout_seconds
    db.add(
        AuditLog(
            user_id=operator.id,
            action="performance.update_report_timeout",
            target=report_key,
            detail=json.dumps(
                {"query_timeout_seconds": payload.query_timeout_seconds}, ensure_ascii=False
            ),
        )
    )
    await db.commit()
    await db.refresh(dashboard)
    return _report_item(dashboard)
