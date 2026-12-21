"""数据连接服务：密码加密、默认连接、按连接解析取数方言与默认模式。

- 报表 SQL 的 connection 字段填连接名；不填时用默认连接
- 库里还没有任何连接记录（新库/未迁移）时回退到环境变量的 Doris 配置，
  老部署升级后无需先配置就能继续跑；启动时会把环境变量 Doris 播种成默认连接
- 密码用 Fernet 加密落库，密钥取 CONNECTION_SECRET，留空时从 JWT_SECRET 派生
"""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models import DataConnection

CONNECTION_TYPES = ("doris", "oracle")
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
DEFAULT_PORTS = {"doris": 9030, "oracle": 1521}

# SQL 编译方言：校验器按连接类型切换分页语法与绑定占位符
DIALECT_BY_TYPE = {"doris": "mysql", "oracle": "oracle"}
# sqlglot 解析方言（数据资产表名提取）
PARSE_DIALECT_BY_TYPE = {"doris": "doris", "oracle": "oracle"}


class ConnectionError(ValueError):
    """数据连接不可用（不存在/已停用/配置非法），对外 400。"""


class ConnectionNotFoundError(ConnectionError):
    pass


class ConnectionDisabledError(ConnectionError):
    pass


class ConnectionConfigError(ConnectionError):
    pass


@dataclass(frozen=True)
class ConnectionConfig:
    """解密后的连接配置，供网关、校验器、数据资产解析使用；不直接回传接口。"""

    id: int | None
    name: str
    type: str
    host: str
    port: int
    database: str
    username: str
    password: str

    @property
    def dialect(self) -> str:
        return DIALECT_BY_TYPE.get(self.type, "mysql")

    @property
    def parse_dialect(self) -> str:
        return PARSE_DIALECT_BY_TYPE.get(self.type, "doris")

    @property
    def default_schema(self) -> str:
        """SQL 里不带库/模式前缀的表归属：Doris 用配置的默认库，Oracle 用当前账号同名模式。"""
        if self.type == "oracle":
            return self.username.upper()
        return self.database


def _fernet() -> Fernet:
    settings = get_settings()
    secret = settings.connection_secret or settings.jwt_secret
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_password(plain: str) -> str:
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_password(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ConnectionConfigError(
            "连接密码无法解密（加密密钥可能已变更），请在数据连接页重新填写密码"
        ) from exc


def legacy_doris_config() -> ConnectionConfig:
    """环境变量里的 Doris 配置：启动播种前的兜底，也是测试环境无连接记录时的默认连接。"""
    settings = get_settings()
    return ConnectionConfig(
        id=None,
        name="doris",
        type="doris",
        host=settings.doris_hosts,
        port=settings.doris_port,
        database=settings.doris_database,
        username=settings.doris_user,
        password=settings.doris_password,
    )


def to_config(conn: DataConnection) -> ConnectionConfig:
    return ConnectionConfig(
        id=conn.id,
        name=conn.name,
        type=conn.type,
        host=conn.host,
        port=conn.port,
        database=conn.database or "",
        username=conn.username,
        password=decrypt_password(conn.password_encrypted),
    )


async def get_connection(db: AsyncSession, name: str) -> DataConnection | None:
    return await db.scalar(select(DataConnection).where(DataConnection.name == name))


async def resolve(db: AsyncSession, name: str | None) -> ConnectionConfig:
    """解析报表/开发通道要用的连接：给出连接名则按名查，否则取默认连接。"""
    if name:
        conn = await get_connection(db, name)
        if conn is None:
            raise ConnectionNotFoundError(f"数据连接不存在: {name}")
        if not conn.enabled:
            raise ConnectionDisabledError(f"数据连接已停用: {name}")
        return to_config(conn)

    default = await db.scalar(select(DataConnection).where(DataConnection.is_default.is_(True)))
    if default is None:
        return legacy_doris_config()
    if not default.enabled:
        raise ConnectionDisabledError(f"默认数据连接已停用: {default.name}")
    return to_config(default)


async def default_connection_name(db: AsyncSession) -> str:
    name = await db.scalar(select(DataConnection.name).where(DataConnection.is_default.is_(True)))
    return name or "doris"


async def ensure_default_connection(db: AsyncSession, settings: Settings) -> None:
    """启动播种：连接表为空时把环境变量里的 Doris 写为默认连接，老部署零配置升级。"""
    total = await db.scalar(select(func.count()).select_from(DataConnection))
    if total:
        return
    db.add(
        DataConnection(
            name="doris",
            type="doris",
            host=settings.doris_hosts.split(",")[0].strip(),
            port=settings.doris_port,
            database=settings.doris_database,
            username=settings.doris_user,
            password_encrypted=encrypt_password(settings.doris_password),
            is_default=True,
            enabled=True,
        )
    )
    await db.commit()
