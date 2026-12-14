"""JWT 会话：签发与校验。开发期 Mock 登录与生产企微登录共用同一 JWT 体系。

另提供草稿预览票据：短效、绑定单个报表，避免把登录态 token 拼进 URL。
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import get_settings

PREVIEW_SCOPE = "preview"
# 预览票据有效期：够看一次效果，过期即失效
PREVIEW_TICKET_SECONDS = 300

OAUTH_STATE_SCOPE = "oauth_state"
# 登录跳转 state 有效期：够完成一次授权往返即可
OAUTH_STATE_SECONDS = 300


def create_access_token(user_id: int, expires_minutes: int | None = None) -> str:
    settings = get_settings()
    minutes = settings.jwt_expire_minutes if expires_minutes is None else expires_minutes
    payload = {
        "sub": str(user_id),
        "exp": datetime.now(UTC) + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> int | None:
    """解析会话 token 返回用户 id；无效、过期、或不是会话凭证返回 None。"""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        # 预览票据带 scope，不能当会话用
        if payload.get("scope"):
            return None
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def create_preview_ticket(
    user_id: int,
    report_key: str,
    expires_seconds: int = PREVIEW_TICKET_SECONDS,
) -> str:
    """签发草稿预览票据：绑定用户 + 报表，默认 5 分钟有效。"""
    settings = get_settings()
    payload = {
        "sub": str(user_id),
        "scope": PREVIEW_SCOPE,
        "rk": report_key,
        "exp": datetime.now(UTC) + timedelta(seconds=expires_seconds),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_preview_ticket(ticket: str) -> tuple[int, str] | None:
    """解析预览票据，返回 (用户 id, 报表 key)；无效或过期返回 None。"""
    settings = get_settings()
    try:
        payload = jwt.decode(ticket, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("scope") != PREVIEW_SCOPE:
            return None
        return int(payload["sub"]), str(payload["rk"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def create_oauth_state(provider: str, expires_seconds: int = OAUTH_STATE_SECONDS) -> str:
    """签发登录跳转 state：无状态防伪，绑定 provider 与短有效期。"""
    settings = get_settings()
    payload = {
        "scope": OAUTH_STATE_SCOPE,
        "provider": provider,
        "jti": secrets.token_urlsafe(8),
        "exp": datetime.now(UTC) + timedelta(seconds=expires_seconds),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_oauth_state(state: str) -> str | None:
    """校验 state 并返回其绑定的 provider；无效、过期或类型不符返回 None。"""
    settings = get_settings()
    try:
        payload = jwt.decode(state, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("scope") != OAUTH_STATE_SCOPE:
            return None
        provider = payload.get("provider")
        return str(provider) if provider else None
    except (jwt.PyJWTError, ValueError):
        return None
