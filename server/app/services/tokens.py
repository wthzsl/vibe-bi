"""M1 身份与令牌：个人访问令牌的签发、校验、撤销。

只负责“这支令牌是谁的、还能不能用、能做什么”，不判业务权限（由各模块自己判）。
明文形如 vbt_<43 字符>，库里只存 sha256，泄库也拿不到可用凭证。
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserToken

TOKEN_PREFIX = "vbt_"
SCOPE_WORKSPACE_READ = "workspace:read"
SCOPE_WORKSPACE_WRITE = "workspace:write"
SCOPE_REPORT_PUBLISH = "report:publish"
SCOPE_DEV_QUERY = "dev:query"
ALL_SCOPES: tuple[str, ...] = (
    SCOPE_WORKSPACE_READ,
    SCOPE_WORKSPACE_WRITE,
    SCOPE_REPORT_PUBLISH,
    SCOPE_DEV_QUERY,
)

MAX_TOKEN_DAYS = 365


def _now() -> datetime:
    """库里统一存 naive UTC，避免 SQLite 与 MySQL 时区口径不一致。"""
    return datetime.now(UTC).replace(tzinfo=None)


def is_personal_token(value: str) -> bool:
    return value.startswith(TOKEN_PREFIX)


def hash_token(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def parse_scopes(raw: str) -> set[str]:
    return {item for item in raw.split(",") if item}


def dump_scopes(scopes: list[str]) -> str:
    unknown = [s for s in scopes if s not in ALL_SCOPES]
    if unknown:
        raise ValueError(f"未知的 scope: {', '.join(unknown)}")
    return ",".join(dict.fromkeys(scopes))


async def issue_token(
    db: AsyncSession,
    *,
    user_id: int,
    name: str,
    scopes: list[str],
    expires_days: int | None,
) -> tuple[UserToken, str]:
    """创建令牌，返回 (记录, 明文)。明文只在这里出现一次。"""
    plain = TOKEN_PREFIX + secrets.token_urlsafe(32)
    days = None if expires_days is None else max(1, min(expires_days, MAX_TOKEN_DAYS))
    record = UserToken(
        user_id=user_id,
        name=name,
        display_prefix=plain[:12],
        token_hash=hash_token(plain),
        scopes=dump_scopes(scopes),
        expires_at=None if days is None else _now() + timedelta(days=days),
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return record, plain


async def authenticate(db: AsyncSession, plain: str) -> UserToken | None:
    """校验明文令牌：不存在 / 已撤销 / 已过期都返回 None；命中则刷新 last_used_at。"""
    if not is_personal_token(plain):
        return None
    record = await db.scalar(select(UserToken).where(UserToken.token_hash == hash_token(plain)))
    if record is None or record.revoked_at is not None:
        return None
    if record.expires_at is not None and record.expires_at <= _now():
        return None
    record.last_used_at = _now()
    await db.commit()
    return record


async def revoke(db: AsyncSession, token_id: int, user_id: int) -> UserToken | None:
    """撤销自己的令牌；重复撤销幂等返回原记录，别人的令牌返回 None。"""
    record = await db.scalar(select(UserToken).where(UserToken.id == token_id))
    if record is None or record.user_id != user_id:
        return None
    if record.revoked_at is None:
        record.revoked_at = _now()
        await db.commit()
    return record


async def list_for_user(db: AsyncSession, user_id: int) -> list[UserToken]:
    rows = await db.scalars(
        select(UserToken).where(UserToken.user_id == user_id).order_by(UserToken.id.desc())
    )
    return list(rows.all())
