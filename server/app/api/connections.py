"""数据连接管理 API（仅 admin）：增删改、启停、设默认、测试连接。

密码只写不读：接口只返回 has_password 标记，密文用 Fernet 加密落库；
连接名创建后不可改（报表 SQL 与数据资产按连接名引用）。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.db import get_db
from app.models import AuditLog, DataConnection, User
from app.services import connections
from app.services.connections import (
    DEFAULT_PORTS,
    NAME_PATTERN,
    ConnectionConfig,
    ConnectionConfigError,
    decrypt_password,
    encrypt_password,
    to_config,
)
from app.services.connections import (
    ConnectionError as ConnectionServiceError,
)
from app.services.gateway import ping_connection

router = APIRouter(prefix="/api/admin/connections", tags=["connections"])

admin_only = require_roles("admin")

ConnectionType = Literal["doris", "oracle"]


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=32)
    type: ConnectionType
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=0, ge=0, le=65535)
    database: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(default="", max_length=256)
    is_default: bool = False
    enabled: bool = True


class ConnectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str | None = Field(default=None, min_length=1, max_length=128)
    username: str | None = Field(default=None, min_length=1, max_length=128)
    # 留空表示不改密码
    password: str | None = Field(default=None, max_length=256)
    is_default: bool | None = None
    enabled: bool | None = None


class ConnectionProbe(BaseModel):
    """编辑表单里未保存的配置试连；password 留空且带 connection_id 时用已保存密码。"""

    model_config = ConfigDict(extra="forbid")

    connection_id: int | None = None
    type: ConnectionType
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=0, ge=0, le=65535)
    database: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(default="", max_length=256)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _item(conn: DataConnection) -> dict:
    return {
        "id": conn.id,
        "name": conn.name,
        "type": conn.type,
        "host": conn.host,
        "port": conn.port,
        "database": conn.database or "",
        "username": conn.username,
        "is_default": conn.is_default,
        "enabled": conn.enabled,
        "has_password": bool(conn.password_encrypted),
        "created_at": _iso(conn.created_at),
        "updated_at": _iso(conn.updated_at),
    }


async def _get_or_404(db: AsyncSession, connection_id: int) -> DataConnection:
    conn = await db.get(DataConnection, connection_id)
    if conn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="数据连接不存在")
    return conn


async def _clear_default(db: AsyncSession, keep_id: int | None = None) -> None:
    stmt = update(DataConnection).where(DataConnection.is_default.is_(True))
    if keep_id is not None:
        stmt = stmt.where(DataConnection.id != keep_id)
    await db.execute(stmt.values(is_default=False))


@router.get("")
async def list_connections(
    db: AsyncSession = Depends(get_db), _: User = Depends(admin_only)
) -> dict:
    """数据连接清单（按默认连接优先、名称排序），不返回密码。"""
    rows = (
        await db.scalars(
            select(DataConnection).order_by(DataConnection.is_default.desc(), DataConnection.name)
        )
    ).all()
    return {"items": [_item(row) for row in rows], "total": len(rows)}


async def _probe(config: ConnectionConfig) -> dict:
    try:
        await ping_connection(config)
    except (ConnectionConfigError, ConnectionServiceError) as exc:
        return {"ok": False, "message": str(exc)}
    except TimeoutError:
        return {"ok": False, "message": "连接超时（5 秒）"}
    except Exception as exc:  # noqa: BLE001 - 驱动异常类型多，原样转成界面提示
        return {"ok": False, "message": f"连接失败：{exc}"}
    return {"ok": True, "message": "连接成功"}


@router.post("/probe")
async def probe_connection(
    payload: ConnectionProbe,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> dict:
    """按表单当前值试连（不必先保存）；密码留空时编辑场景复用已保存密码。"""
    password = payload.password
    if not password and payload.connection_id is not None:
        saved = await _get_or_404(db, payload.connection_id)
        try:
            password = decrypt_password(saved.password_encrypted)
        except ConnectionConfigError as exc:
            return {"ok": False, "message": str(exc)}
    config = ConnectionConfig(
        id=payload.connection_id,
        name="probe",
        type=payload.type,
        host=payload.host.strip(),
        port=payload.port or DEFAULT_PORTS[payload.type],
        database=payload.database.strip(),
        username=payload.username.strip(),
        password=password,
    )
    return await _probe(config)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_connection(
    payload: ConnectionCreate,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """新建数据连接：名称需满足小写标识符规则且唯一，端口留空用类型默认端口。"""
    name = payload.name.strip()
    if not NAME_PATTERN.match(name):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="连接名只能是小写字母开头的小写字母/数字/下划线，长度 2-32",
        )
    if await connections.get_connection(db, name) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"连接名已存在：{name}")

    if payload.is_default:
        await _clear_default(db)
    conn = DataConnection(
        name=name,
        type=payload.type,
        host=payload.host.strip(),
        port=payload.port or DEFAULT_PORTS[payload.type],
        database=payload.database.strip(),
        username=payload.username.strip(),
        password_encrypted=encrypt_password(payload.password),
        is_default=payload.is_default,
        enabled=payload.enabled,
    )
    db.add(conn)
    await db.flush()
    db.add(
        AuditLog(
            user_id=operator.id,
            action="connection.create",
            target=name,
            detail=json.dumps(
                {
                    "type": conn.type,
                    "host": conn.host,
                    "port": conn.port,
                    "is_default": conn.is_default,
                },
                ensure_ascii=False,
            ),
        )
    )
    await db.commit()
    await db.refresh(conn)
    return _item(conn)


@router.put("/{connection_id}")
async def update_connection(
    connection_id: int,
    payload: ConnectionUpdate,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """修改数据连接：名称与类型不可改；password 留空/不传则保留原密码。"""
    conn = await _get_or_404(db, connection_id)
    changed: list[str] = []
    if payload.host is not None and payload.host.strip() != conn.host:
        conn.host = payload.host.strip()
        changed.append("host")
    if payload.port is not None and payload.port != conn.port:
        conn.port = payload.port
        changed.append("port")
    if payload.database is not None and payload.database.strip() != conn.database:
        conn.database = payload.database.strip()
        changed.append("database")
    if payload.username is not None and payload.username.strip() != conn.username:
        conn.username = payload.username.strip()
        changed.append("username")
    if payload.password:
        conn.password_encrypted = encrypt_password(payload.password)
        changed.append("password")
    if payload.enabled is not None and payload.enabled != conn.enabled:
        conn.enabled = payload.enabled
        changed.append("enabled")
    if payload.is_default is not None and payload.is_default != conn.is_default:
        if payload.is_default:
            await _clear_default(db, keep_id=conn.id)
        conn.is_default = payload.is_default
        changed.append("is_default")

    db.add(
        AuditLog(
            user_id=operator.id,
            action="connection.update",
            target=conn.name,
            detail=json.dumps({"changed": changed}, ensure_ascii=False),
        )
    )
    await db.commit()
    await db.refresh(conn)
    return _item(conn)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    connection_id: int,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> None:
    """删除数据连接：默认连接不能删（先设其他连接为默认）；引用它的报表查询会报连接不存在。"""
    conn = await _get_or_404(db, connection_id)
    if conn.is_default:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="默认数据连接不能删除，请先把其他连接设为默认",
        )
    name = conn.name
    await db.delete(conn)
    db.add(
        AuditLog(
            user_id=operator.id,
            action="connection.delete",
            target=name,
            detail=json.dumps({"type": conn.type, "host": conn.host}, ensure_ascii=False),
        )
    )
    await db.commit()
    gateway = get_gateway_safe()
    if gateway is not None:
        await gateway.invalidate(name)


def get_gateway_safe():
    """取全局网关；测试环境可能用 FakeGateway 覆盖依赖，没有 invalidate 就跳过。"""
    from app.services.gateway import _gateway

    if _gateway is not None and hasattr(_gateway, "invalidate"):
        return _gateway
    return None


@router.post("/{connection_id}/test")
async def test_connection(
    connection_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> dict:
    """按已保存配置试连并执行探活查询，返回 ok/message（不抛 500）。"""
    conn = await _get_or_404(db, connection_id)
    try:
        config = to_config(conn)
    except ConnectionConfigError as exc:
        return {"ok": False, "message": str(exc)}
    return await _probe(config)
