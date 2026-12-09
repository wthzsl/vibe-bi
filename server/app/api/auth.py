"""认证：账号密码登录（开发/自建账号体系）+ 当前用户信息。

生产接入企微 OAuth 时替换 login 实现、复用 JWT。
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes
from app.core.db import get_db
from app.core.passwords import verify_password
from app.core.security import create_access_token
from app.models import AuditLog, User, UserAttribute
from app.schemas.user import LoginRequest, LoginResponse, UserProfile

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _bad_credentials() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="工号或密码错误",
    )


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> LoginResponse:
    """工号密码登录：工号由管理员预先创建，不存在自注册。"""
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
