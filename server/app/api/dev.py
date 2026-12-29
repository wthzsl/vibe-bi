"""开发通道：给 MCP / 开发者直接查元数据与试跑 SQL，交付前自证口径。

与报表取数不同，这里没有报表模板与行级过滤：权限由数据连接只读账号本身决定。
仍保留最低护栏：只允许单条查询、禁 DML/DDL、结果强制分页、每次调用写审计。
多数据连接通过 connection 参数指定（连接名），不传走默认连接。
"""

from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_user_role_codes, require_roles
from app.core.config import get_settings
from app.core.db import get_db
from app.models import AuditLog, DataConnection, User
from app.services import connections, data_assets, performance
from app.services.connections import ConnectionConfig
from app.services.db_metadata import fetch_columns, fetch_tables
from app.services.gateway import QueryExecutor, get_gateway
from app.services.validator import QueryValidationError, prepare_live_sql

router = APIRouter(prefix="/api/dev", tags=["dev"])

# 登录态 JWT 也要校验角色：只有开发者/管理员能拿裸 SQL 通道
dev_only = require_roles("developer", "admin")


class DevQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=20000)
    limit: int = Field(default=200, ge=1, le=5000)
    connection: str | None = Field(default=None, max_length=32)


class DevQueryResult(BaseModel):
    columns: list[str]
    rows: list[dict]
    row_count: int
    truncated: bool
    duration_ms: int


async def _resolve_connection(db: AsyncSession, name: str | None) -> ConnectionConfig:
    try:
        return await connections.resolve(db, name)
    except connections.ConnectionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None


@router.get("/connections")
async def list_connections(
    user: User = Depends(dev_only),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """列出可用数据连接（名称/类型/默认库），供开发者与 MCP 选择 connection 参数。"""
    rows = (
        await db.scalars(
            select(DataConnection)
            .where(DataConnection.enabled.is_(True))
            .order_by(DataConnection.is_default.desc(), DataConnection.name)
        )
    ).all()
    default_name = await connections.default_connection_name(db)
    items = [
        {
            "name": row.name,
            "type": row.type,
            "database": row.database or "",
            "is_default": row.name == default_name,
        }
        for row in rows
    ]
    if not items:
        legacy = connections.legacy_doris_config()
        items.append(
            {
                "name": legacy.name,
                "type": legacy.type,
                "database": legacy.database or "",
                "is_default": True,
            }
        )
    return {"connections": items, "total": len(items)}


@router.get("/tables")
async def list_tables(
    database: str | None = Query(default=None, description="只看某个库/模式，如 dwd"),
    keyword: str | None = Query(default=None, max_length=64, description="按表名模糊搜索"),
    connection: str | None = Query(
        default=None, max_length=32, description="数据连接名，不传走默认"
    ),
    user: User = Depends(dev_only),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
) -> dict:
    """列出数据连接里可访问的表（默认排除系统库），按业务数据资产标签过滤，按库 + 表名 排序。"""
    config = await _resolve_connection(db, connection)
    try:
        rows = await fetch_tables(gateway, config, database=database, keyword=keyword)
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="元数据查询超时"
        ) from None
    except Exception as exc:  # noqa: BLE001 - 数据库错误统一转 502
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"读取表清单失败：{exc}"
        ) from None

    roles = await get_user_role_codes(db, user.id)
    pairs = [
        (
            str(row.get("database") or "").strip().lower(),
            str(row.get("table") or "").strip().lower(),
        )
        for row in rows
    ]
    enabled = await data_assets.assets_enabled(db)
    scope = await data_assets.get_user_tag_scope(db, user, roles) if enabled else None
    assets = (
        await data_assets.fetch_assets(db, pairs, connection_name=config.name) if enabled else {}
    )

    items: list[dict] = []
    for row, key in zip(rows, pairs, strict=True):
        asset = assets.get(key)
        if enabled and not data_assets.can_use_asset(scope, asset):
            continue
        items.append(
            {
                "database": row.get("database"),
                "table": row.get("table"),
                "comment": row.get("comment") or "",
                "tags": data_assets.parse_tags(asset.tags) if asset else [],
            }
        )
    return {"connection": config.name, "tables": items, "total": len(items)}


@router.get("/tables/{table}/columns")
async def describe_table(
    table: str,
    connection: str | None = Query(
        default=None, max_length=32, description="数据连接名，不传走默认"
    ),
    user: User = Depends(dev_only),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
) -> dict:
    """查看表字段（名称/类型/是否可空/注释）；table 写成 库名.表名（Oracle 为 模式.表）。"""
    if "." not in table:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="表名请写成 库名.表名，如 dwd.xxx"
        )
    database, name = table.split(".", 1)
    config = await _resolve_connection(db, connection)

    roles = await get_user_role_codes(db, user.id)
    try:
        await data_assets.check_tables_allowed(
            db,
            user,
            roles,
            [(database.strip().lower(), name.strip().lower())],
            connection_name=config.name,
        )
    except data_assets.DataScopeError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None

    try:
        columns = await fetch_columns(gateway, config, database, name)
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="元数据查询超时"
        ) from None
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"读取字段失败：{exc}"
        ) from None

    if not columns:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"表不存在：{table}")

    return {"table": table, "connection": config.name, "columns": columns}


@router.post("/query", response_model=DevQueryResult)
async def run_dev_query(
    payload: DevQuery,
    user: User = Depends(dev_only),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
) -> DevQueryResult:
    """试跑一条只读 SQL，返回列与行；用于开发时确认口径，结果不进缓存。"""
    settings = get_settings()
    limit = min(payload.limit, settings.query_limit)
    config = await _resolve_connection(db, payload.connection)
    try:
        sql = prepare_live_sql(payload.sql, limit, config.dialect)
    except QueryValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    roles = await get_user_role_codes(db, user.id)
    try:
        await data_assets.check_sql_allowed(db, user, roles, payload.sql, connection=config)
    except data_assets.TableParseError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    except data_assets.DataScopeError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None

    started = time.monotonic()
    timeout_seconds = await performance.get_default_query_timeout(db)
    try:
        columns, rows = await gateway.execute(sql, (), config, timeout=timeout_seconds)
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"查询超时（>{timeout_seconds}s），请缩小范围",
        ) from None
    except Exception as exc:  # noqa: BLE001 - 语法/权限错误原样回传，方便开发者修正
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"查询失败：{exc}"
        ) from None
    duration_ms = int((time.monotonic() - started) * 1000)

    db.add(
        AuditLog(
            user_id=user.id,
            action="dev.query",
            target="live_sql",
            detail=json.dumps(
                {
                    "sql": sql[:4000],
                    "connection": config.name,
                    "row_count": len(rows),
                    "duration_ms": duration_ms,
                },
                ensure_ascii=False,
            ),
        )
    )
    await db.commit()

    return DevQueryResult(
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=len(rows) >= limit,
        duration_ms=duration_ms,
    )
