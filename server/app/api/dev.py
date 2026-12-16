"""开发通道：给 MCP / 开发者直接查元数据与试跑 SQL，交付前自证口径。

与报表取数不同，这里没有报表模板与行级过滤：权限由 Doris 只读账号本身决定。
仍保留最低护栏：只允许单条查询、禁 DML/DDL、结果强制 LIMIT、每次调用写审计。
"""

from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_user_role_codes, require_roles
from app.core.config import get_settings
from app.core.db import get_db
from app.models import AuditLog, User
from app.services import data_assets
from app.services.gateway import QueryExecutor, get_gateway
from app.services.validator import QueryValidationError, prepare_live_sql

router = APIRouter(prefix="/api/dev", tags=["dev"])

# 登录态 JWT 也要校验角色：只有开发者/管理员能拿裸 SQL 通道
dev_only = require_roles("developer", "admin")

SYSTEM_SCHEMAS = ("information_schema", "mysql", "__internal_schema", "sys")


class DevQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=20000)
    limit: int = Field(default=200, ge=1, le=5000)


class DevQueryResult(BaseModel):
    columns: list[str]
    rows: list[dict]
    row_count: int
    truncated: bool
    duration_ms: int


@router.get("/tables")
async def list_tables(
    database: str | None = Query(default=None, description="只看某个库，如 dwd"),
    keyword: str | None = Query(default=None, max_length=64, description="按表名模糊搜索"),
    user: User = Depends(dev_only),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
) -> dict:
    """列出 Doris 中可访问的表（默认排除系统库），按业务域权限过滤，按 库 + 表名 排序。"""
    sql = (
        "SELECT table_schema, table_name, table_comment "
        "FROM information_schema.tables "
        f"WHERE table_schema NOT IN ({', '.join(['%s'] * len(SYSTEM_SCHEMAS))})"
    )
    params: list = list(SYSTEM_SCHEMAS)
    if database:
        sql += " AND table_schema = %s"
        params.append(database)
    if keyword:
        sql += " AND table_name LIKE %s"
        params.append(f"%{keyword}%")
    sql += " ORDER BY table_schema, table_name LIMIT 2000"

    try:
        _, rows = await gateway.execute(sql, tuple(params))
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="元数据查询超时"
        ) from None
    except Exception as exc:  # noqa: BLE001 - Doris 错误统一转 502
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"读取表清单失败：{exc}"
        ) from None

    roles = await get_user_role_codes(db, user.id)
    pairs = [
        (
            str(row.get("table_schema") or "").strip().lower(),
            str(row.get("table_name") or "").strip().lower(),
        )
        for row in rows
    ]
    enabled = await data_assets.assets_enabled(db)
    scope = await data_assets.get_user_domain_scope(db, user, roles) if enabled else None
    assets = await data_assets.fetch_assets(db, pairs) if enabled else {}

    items: list[dict] = []
    for row, key in zip(rows, pairs, strict=True):
        asset = assets.get(key)
        if enabled and not data_assets.can_use_asset(scope, asset):
            continue
        tags = data_assets.parse_tags(asset.tags) if asset else []
        domain = tags[0] if tags and tags[0] in data_assets.DOMAIN_CODES else None
        items.append(
            {
                "database": row.get("table_schema"),
                "table": row.get("table_name"),
                "comment": row.get("table_comment") or "",
                "domain": domain,
                "domain_name": data_assets.DOMAIN_NAMES.get(domain) if domain else None,
                "tags": tags,
            }
        )
    return {"tables": items, "total": len(items)}


@router.get("/tables/{table}/columns")
async def describe_table(
    table: str,
    user: User = Depends(dev_only),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
) -> dict:
    """查看表字段（名称/类型/是否可空/注释）；table 需写成 库名.表名。"""
    if "." not in table:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="表名请写成 库名.表名，如 dwd.xxx"
        )
    database, name = table.split(".", 1)

    roles = await get_user_role_codes(db, user.id)
    try:
        await data_assets.check_tables_allowed(db, user, roles, [(database, name)])
    except data_assets.DataScopeError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None

    sql = (
        "SELECT column_name, data_type, is_nullable, column_comment "
        "FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = %s "
        "ORDER BY ordinal_position"
    )
    try:
        _, rows = await gateway.execute(sql, (database, name))
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="元数据查询超时"
        ) from None
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"读取字段失败：{exc}"
        ) from None

    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"表不存在：{table}")

    return {
        "table": table,
        "columns": [
            {
                "name": row.get("column_name"),
                "type": row.get("data_type"),
                "nullable": str(row.get("is_nullable")).upper() == "YES",
                "comment": row.get("column_comment") or "",
            }
            for row in rows
        ],
    }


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
    try:
        sql = prepare_live_sql(payload.sql, limit)
    except QueryValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    roles = await get_user_role_codes(db, user.id)
    try:
        await data_assets.check_sql_allowed(db, user, roles, sql)
    except data_assets.TableParseError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    except data_assets.DataScopeError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None

    started = time.monotonic()
    try:
        columns, rows = await gateway.execute(sql, ())
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"查询超时（>{settings.query_timeout_seconds}s），请缩小范围",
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
                {"sql": sql[:4000], "row_count": len(rows), "duration_ms": duration_ms},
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
