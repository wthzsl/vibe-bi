"""查询网关 API：浏览器只发 report_id/query_id/params，SQL 永不离开服务端。

执行链路：登录校验 → 报表/查询存在性 → 解析数据连接 → 用户属性 → 行级过滤注入 →
黑名单/分页改写（按连接方言）→ 缓存 → 连接对应数据库执行 → 审计。
"""

from __future__ import annotations

import csv
import io
import time
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes
from app.core.config import get_settings
from app.core.db import SessionLocal, get_db
from app.models import Dashboard, QueryLog, User
from app.services import connections, data_assets, performance
from app.services import dashboard_service as dashboard_svc
from app.services.cache import TTLCache
from app.services.connections import ConnectionConfig
from app.services.dashboard_store import (
    DashboardNotFoundError,
    DashboardStore,
    FileDashboardStore,
    PublishedDashboardStore,
)
from app.services.gateway import QueryExecutor, get_gateway
from app.services.user_attrs import load_user_attributes
from app.services.validator import CompiledQuery, QueryValidationError, compile_query

router = APIRouter(prefix="/api/query", tags=["query"])

_query_cache = TTLCache()


class QueryRequest(BaseModel):
    # 只允许 report_id/query_id/params/draft；含 SQL 片段等多余字段一律拒绝（验收 #3）
    model_config = ConfigDict(extra="forbid")

    report_id: str
    query_id: str
    params: dict = {}
    # 仅开发期：读 workspace 草稿（asset.json）而非已上线版本，
    # 让本地预览器能验证尚未上线的 SQL；仍走全部校验与行级过滤。
    draft: bool = False


class QueryResponse(BaseModel):
    columns: list[str]
    rows: list[dict]
    row_count: int
    truncated: bool
    cache_hit: bool
    duration_ms: int


def get_dashboard_store(db: AsyncSession = Depends(get_db)) -> DashboardStore:
    """库内当前版本优先；开发期允许回退到本地 reports 目录。"""
    settings = get_settings()
    fallback = (
        FileDashboardStore(Path(settings.reports_root))
        if settings.dashboard_file_fallback
        else None
    )
    return PublishedDashboardStore(db, fallback)


async def _write_query_log(
    db: AsyncSession,
    user_id: int,
    report_id: str,
    query_id: str,
    connection: str,
    sql_text: str,
    row_count: int,
    duration_ms: int,
    cache_hit: bool,
) -> None:
    db.add(
        QueryLog(
            user_id=user_id,
            report_id=report_id,
            query_id=query_id,
            connection=connection,
            sql_text=sql_text,
            row_count=row_count,
            duration_ms=duration_ms,
            cache_hit=cache_hit,
        )
    )
    await db.commit()


async def _prepare(
    payload: QueryRequest,
    user: User,
    db: AsyncSession,
    store: DashboardStore,
    limit: int | None = None,
    *,
    viewer_roles: set[str] | None = None,
    bypass_row_filters: bool = False,
) -> tuple[dict, dict, CompiledQuery, ConnectionConfig]:
    """加载 manifest → 定位 query → 解析数据连接 → 行级过滤注入 + 分页改写。

    查询与导出共用同一执行链路，权限只发生在这里（运行态）；
    limit 默认走交互查询护栅，导出时可放宽（export_limit）。
    bypass_row_filters 只给分享链接用：生成人是开发者，权限即全部数据。
    """
    try:
        config = await store.load(
            payload.report_id,
            viewer_id=user.id,
            viewer_roles=viewer_roles or frozenset(),
        )
    except DashboardNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在") from None

    # 登录态取数/导出与页面共用可见范围校验；分享链接以 bypass_row_filters 走独立通道
    if not bypass_row_filters and viewer_roles is not None:
        dashboard = await db.scalar(
            select(Dashboard).where(Dashboard.report_key == payload.report_id)
        )
        if dashboard is not None and not await dashboard_svc.can_view(
            db, dashboard, user, set(viewer_roles)
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该报表")

    query_def = (config.get("queries") or {}).get(payload.query_id)
    if query_def is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="查询不存在")

    try:
        connection = await connections.resolve(db, query_def.get("connection"))
    except connections.ConnectionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    # 数据权限只约束开发者（试跑/草稿预览/预览）；查看者由报表可见范围管，分享链接不检查
    roles = viewer_roles or frozenset()
    if "developer" in roles:
        try:
            await data_assets.check_sql_allowed(
                db, user, roles, query_def["sql"], connection=connection
            )
        except data_assets.TableParseError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
        except data_assets.DataScopeError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None

    user_attrs = await load_user_attributes(db, user)

    settings = get_settings()
    try:
        compiled = compile_query(
            sql_template=query_def["sql"],
            params=payload.params,
            row_filters=config.get("row_filters"),
            user_attrs=user_attrs,
            limit=limit if limit is not None else settings.query_limit,
            bypass_row_filters=bypass_row_filters,
            dialect=connection.dialect,
        )
    except QueryValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return config, query_def, compiled, connection


async def run_query_core(
    payload: QueryRequest,
    user: User,
    db: AsyncSession,
    gateway: QueryExecutor,
    store: DashboardStore,
    *,
    viewer_roles: set[str] | None = None,
    bypass_row_filters: bool = False,
    limit: int | None = None,
) -> QueryResponse:
    """取数主链路：权限注入 → 缓存 → 数据连接执行 → 审计；登录态与分享链接共用。

    viewer_roles 仅登录态传入，用于作者/管理员预览已下线报表；分享链接不传。
    bypass_row_filters 仅分享链接传入：按生成人（开发者）的全量权限取数。
    limit 不传走交互查询护栅；AI 点评等内部调用可收紧，避免把大结果集发给模型。
    """
    settings = get_settings()
    effective_limit = limit if limit is not None else settings.query_limit
    config, query_def, compiled, connection = await _prepare(
        payload,
        user,
        db,
        store,
        limit=effective_limit,
        viewer_roles=viewer_roles,
        bypass_row_filters=bypass_row_filters,
    )

    ttl = int(query_def.get("cache_ttl", settings.cache_ttl_seconds))
    cache_key = _query_cache.make_key(f"{connection.name}\x00{compiled.sql}", compiled.params)

    if ttl > 0:
        cached = _query_cache.get(cache_key)
        if cached is not None:
            await _write_query_log(
                db,
                user.id,
                payload.report_id,
                payload.query_id,
                connection.name,
                compiled.sql,
                cached["row_count"],
                0,
                True,
            )
            return QueryResponse(**cached, cache_hit=True, duration_ms=0)

    started = time.monotonic()
    timeout_seconds = await performance.effective_query_timeout(db, payload.report_id)
    try:
        columns, rows = await gateway.execute(
            compiled.sql, compiled.params, connection, timeout=timeout_seconds
        )
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"查询超时（>{timeout_seconds}s），请缩小筛选范围",
        ) from None
    duration_ms = int((time.monotonic() - started) * 1000)

    result = {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": len(rows) >= effective_limit,
    }
    if ttl > 0:
        _query_cache.set(cache_key, result, ttl)

    await _write_query_log(
        db,
        user.id,
        payload.report_id,
        payload.query_id,
        connection.name,
        compiled.sql,
        len(rows),
        duration_ms,
        False,
    )
    return QueryResponse(**result, cache_hit=False, duration_ms=duration_ms)


@router.post("", response_model=QueryResponse)
async def run_query(
    payload: QueryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
    store: DashboardStore = Depends(get_dashboard_store),
) -> QueryResponse:
    settings = get_settings()
    if payload.draft:
        # 生产关闭 dashboard_file_fallback 后此入口自动失效
        if not settings.dashboard_file_fallback:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="草稿查询仅在开发环境开放"
            )
        store = FileDashboardStore(Path(settings.workspace_root))

    roles = await get_user_role_codes(db, user.id)
    return await run_query_core(payload, user, db, gateway, store, viewer_roles=roles)


def _csv_text(
    columns: list[str], rows: list[dict], column_labels: dict[str, str], with_header: bool
) -> str:
    """单批结果转 CSV 文本（不含 BOM，BOM 只在首块前加一次）。"""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    if with_header:
        writer.writerow([column_labels.get(col, col) for col in columns])
    for row in rows:
        writer.writerow([row.get(col, "") for col in columns])
    return buffer.getvalue()


async def _log_export(
    user_id: int,
    report_id: str,
    query_id: str,
    connection: str,
    sql_text: str,
    row_count: int,
    duration_ms: int,
) -> None:
    """流式导出结束后写审计（请求级 session 此时可能已关闭，自建会话）。"""
    try:
        async with SessionLocal() as session:
            session.add(
                QueryLog(
                    user_id=user_id,
                    report_id=report_id,
                    query_id=query_id,
                    connection=connection,
                    sql_text=sql_text,
                    row_count=row_count,
                    duration_ms=duration_ms,
                    cache_hit=False,
                )
            )
            await session.commit()
    except Exception:  # noqa: BLE001 - 审计失败不能弄坏已经发出的下载
        pass


@router.post("/export/csv", response_class=StreamingResponse)
async def export_csv(
    payload: QueryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
    store: DashboardStore = Depends(get_dashboard_store),
) -> StreamingResponse:
    """导出 CSV：走与 /api/query 相同的行级权限链路，仅后端生成。

    大数据量：服务端用游标分批读（fetchmany）+ 分块回传，内存不随行数增长；
    上限由 export_limit 控制（默认 10 万行），超时单独放宽。
    """
    settings = get_settings()
    roles = await get_user_role_codes(db, user.id)
    config, _query_def, compiled, connection = await _prepare(
        payload, user, db, store, limit=settings.export_limit, viewer_roles=roles
    )

    export = config.get("export") or {}
    if not export.get("enabled", True):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该报表未开启导出")
    allowed_queries = export.get("queries") or []
    if allowed_queries and payload.query_id not in allowed_queries:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该查询不在导出范围")

    # 导出超时跟随报表查询超时（报表单独设置较大值时放宽；未设置时保留导出自身的下限）
    report_timeout = await performance.effective_query_timeout(db, payload.report_id)
    export_timeout = max(settings.export_timeout_seconds, report_timeout)

    started = time.monotonic()
    source = gateway.stream(
        compiled.sql,
        compiled.params,
        batch_size=settings.export_batch_size,
        timeout=export_timeout,
        connection=connection,
    )
    # 先拉第一批：失败（超时/SQL 错误）能在发响应头之前返回准确状态码
    try:
        first = await anext(source)
    except TimeoutError:
        await source.aclose()
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="导出超时，请缩小筛选范围"
        ) from None
    except Exception as exc:  # noqa: BLE001 - 数据库执行错误统一转 502
        await source.aclose()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"导出失败：{exc}"
        ) from None

    column_labels = export.get("column_labels") or {}

    async def body() -> AsyncIterator[str]:
        total = 0
        try:
            columns, rows = first
            total += len(rows)
            # UTF-8 BOM 保证 Excel 直接打开不乱码
            yield "\ufeff" + _csv_text(columns, rows, column_labels, with_header=True)
            async for columns, rows in source:
                if not rows:
                    continue
                total += len(rows)
                yield _csv_text(columns, rows, column_labels, with_header=False)
        finally:
            await source.aclose()
            await _log_export(
                user.id,
                payload.report_id,
                payload.query_id,
                connection.name,
                compiled.sql,
                total,
                int((time.monotonic() - started) * 1000),
            )

    filename = f"{payload.report_id}_{payload.query_id}.csv"
    return StreamingResponse(
        body(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/clear-cache")
async def clear_cache(user: User = Depends(get_current_user)) -> dict:
    """管理辅助：清空查询结果缓存（M7 将收紧为 admin 角色）。"""
    _query_cache.clear()
    return {"cleared": True}
