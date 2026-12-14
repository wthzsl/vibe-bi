"""认证：账号密码登录 + 可插拔 SSO（企微等）。

所有登录方式最终都签发同一种 JWT；角色与权限判定与登录方式无关。
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes
from app.core.config import get_settings
from app.core.db import get_db
from app.core.identity.registry import (
    build_sso_providers,
    local_login_enabled,
    provider_catalog,
)
from app.core.identity.wecom import WeComError
from app.core.passwords import verify_password
from app.core.security import create_access_token, create_oauth_state, decode_oauth_state
from app.models import AuditLog, User, UserAttribute
from app.schemas.user import LoginRequest, LoginResponse, UserProfile
from app.services.identity_provisioning import ProvisioningError, resolve_or_provision

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _bad_credentials() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="账号或密码错误",
    )


@router.get("/providers")
async def list_providers() -> list[dict[str, str]]:
    """登录页渲染用：只返回当前真正可用的登录方式。"""
    return provider_catalog(get_settings())


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> LoginResponse:
    """账号密码登录：账号由管理员预先创建，不存在自注册。"""
    if not local_login_enabled(get_settings()):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号密码登录未启用")

    external_id = f"mock:{payload.employee_id.strip()}"
    user = await db.scalar(select(User).where(User.external_id == external_id))

    if user is None or not verify_password(payload.password, user.password_hash):
        db.add(
            AuditLog(user_id=user.id if user else None, action="login.failed", target=external_id)
        )
        await db.commit()
        raise _bad_credentials()
    if user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="用户已停用")

    db.add(AuditLog(user_id=user.id, action="login", target=external_id))
    await db.commit()
    return LoginResponse(access_token=create_access_token(user.id))


@router.get("/oauth/{provider_code}/authorize")
async def oauth_authorize(provider_code: str) -> dict[str, str]:
    """返回跳转地址；登录页直接 window.location 打开即可。"""
    provider = build_sso_providers(get_settings()).get(provider_code)
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="登录方式未启用")
    return {"authorize_url": await provider.authorize_url(create_oauth_state(provider_code))}


@router.get("/oauth/{provider_code}/callback")
async def oauth_callback(
    provider_code: str,
    code: str | None = None,
    state: str = "",
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """SSO 回调：换身份 → 落库 → 签发 JWT，再把 token 放 URL fragment 跳回门户。"""
    settings = get_settings()
    provider = build_sso_providers(settings).get(provider_code)
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="登录方式未启用")
    if not code or decode_oauth_state(state) != provider_code:
        return _redirect_error(settings, "登录状态已失效，请重新登录")

    try:
        identity = await provider.exchange(code)
        user = await resolve_or_provision(db, identity, settings)
    except (WeComError, ProvisioningError) as exc:
        return _redirect_error(settings, str(exc))
    if user.status != "active":
        return _redirect_error(settings, "用户已停用")

    db.add(
        AuditLog(
            user_id=user.id,
            action=f"login.{provider_code}",
            target=f"{provider_code}:{identity.external_id}",
        )
    )
    await db.commit()

    base = settings.frontend_base_url.rstrip("/")
    token = quote(create_access_token(user.id))
    return RedirectResponse(f"{base}/login#token={token}")


def _redirect_error(settings, message: str) -> RedirectResponse:
    base = settings.frontend_base_url.rstrip("/")
    return RedirectResponse(f"{base}/login?error={quote(message)}")


@router.get("/me", response_model=UserProfile)
async def me(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    roles = sorted(await get_user_role_codes(db, user.id))
    attrs = (await db.scalars(select(UserAttribute).where(UserAttribute.user_id == user.id))).all()
    return UserProfile(
        id=user.id,
        name=user.name,
        external_id=user.external_id,
        department=user.department,
        roles=roles,
        attributes={a.attr_key: a.attr_value for a in attrs},
    )
