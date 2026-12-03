"""鉴权依赖：当前用户、令牌 scope、角色校验。

两种凭证共用 Authorization: Bearer
- 登录态 JWT：门户用，全权（scopes=None）
- 个人令牌 vbt_...：MCP 远程开发用，按 scope 限权
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import decode_token
from app.models import Role, User, UserRole
from app.services import tokens as token_svc

bearer = HTTPBearer(auto_error=False)


@dataclass
class Credential:
    user: User
    # None = 登录态（全权）；否则是个人令牌被授予的 scope 集合
    scopes: set[str] | None = None
    token_id: int | None = None


async def _load_credential(db: AsyncSession, raw: str) -> Credential | None:
    if token_svc.is_personal_token(raw):
        record = await token_svc.authenticate(db, raw)
        if record is None:
            return None
        user = await db.get(User, record.user_id)
        if user is None or user.status != "active":
            return None
        return Credential(
            user=user,
            scopes=token_svc.parse_scopes(record.scopes),
            token_id=record.id,
        )

    user_id = decode_token(raw)
    if user_id is None:
        return None
    user = await db.get(User, user_id)
    if user is None or user.status != "active":
        return None
    return Credential(user=user)


async def get_credential(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> Credential:
    """解析当前凭证；同一请求内只解一次（结果挂在 request.state）。"""
    cached = getattr(request.state, "credential", None)
    if isinstance(cached, Credential):
        return cached
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录")
    credential = await _load_credential(db, credentials.credentials)
    if credential is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录态无效或已过期")
    request.state.credential = credential
    return credential


async def get_current_user(credential: Credential = Depends(get_credential)) -> User:
    return credential.user


async def get_current_user_optional(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """可选登录：无凭证或凭证无效都返回 None。"""
    if credentials is None:
        return None
    credential = await _load_credential(db, credentials.credentials)
    return None if credential is None else credential.user


def require_scope(scope: str):
    """scope 依赖工厂：登录态放行，个人令牌必须具备该 scope。"""

    async def checker(credential: Credential = Depends(get_credential)) -> User:
        if credential.scopes is not None and scope not in credential.scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"该令牌缺少权限: {scope}",
            )
        return credential.user

    return checker


async def get_user_role_codes(db: AsyncSession, user_id: int) -> set[str]:
    rows = await db.execute(
        select(Role.code)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
    )
    return set(rows.scalars().all())


def require_roles(*role_codes: str):
    """角色校验依赖工厂：命中任一角色即放行，否则 403。"""

    async def checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        roles = await get_user_role_codes(db, user.id)
        if not roles & set(role_codes):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权执行该操作")
        return user

    return checker
