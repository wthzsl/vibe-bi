"""性能管理：全局默认查询超时与报表级超时覆盖的读写与解析。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Dashboard, PerformanceSetting

MIN_QUERY_TIMEOUT_SECONDS = 1
MAX_QUERY_TIMEOUT_SECONDS = 3600


async def _setting_row(db: AsyncSession) -> PerformanceSetting | None:
    return await db.scalar(select(PerformanceSetting).order_by(PerformanceSetting.id).limit(1))


async def get_default_query_timeout(db: AsyncSession) -> int:
    """全局默认查询超时（秒）：后台配置优先，未配置时用服务端配置的默认值。"""
    row = await _setting_row(db)
    if row is None:
        return get_settings().query_timeout_seconds
    return row.default_query_timeout_seconds


async def set_default_query_timeout(db: AsyncSession, seconds: int) -> None:
    row = await _setting_row(db)
    if row is None:
        db.add(PerformanceSetting(default_query_timeout_seconds=seconds))
    else:
        row.default_query_timeout_seconds = seconds
    await db.flush()


async def get_report_query_timeout(db: AsyncSession, report_key: str) -> int | None:
    """报表单独设置的查询超时；未设置返回 None（跟随全局默认）。"""
    return await db.scalar(
        select(Dashboard.query_timeout_seconds).where(Dashboard.report_key == report_key)
    )


async def effective_query_timeout(db: AsyncSession, report_key: str) -> int:
    """报表实际生效的查询超时：报表单独设置优先，否则取全局默认。"""
    override = await get_report_query_timeout(db, report_key)
    if override is not None:
        return override
    return await get_default_query_timeout(db)
