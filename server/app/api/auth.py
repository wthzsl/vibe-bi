"""认证：开发期 Mock 登录 + 当前用户信息。生产接入企微 OAuth 时替换 login 实现、复用 JWT。"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes
from app.core.db import get_db
from app.core.security import create_access_token
from app.models import AuditLog, Role, User, UserAttribute, UserRole
from app.schemas.user import LoginRequest, LoginResponse, UserProfile

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> LoginResponse:
    """Mock 登录：首次登录自动建档并赋予 viewer 角色。

    生产环境替换为企微 OAuth 回调，本函数与 JWT 签发逻辑保持不变。
    """
    external_id = f"mock:{payload.username}"
    user = await db.scalar(select(User).where(User.external_id == external_id))

    if user is None:
        user = User(external_id=external_id, name=payload.username)
        db.add(user)
        await db.flush()
        viewer = await db.scalar(select(Role).where(Role.code == "viewer"))
        if viewer is not None:
            db.add(UserRole(user_id=user.id, role_id=viewer.id))
        db.add(AuditLog(user_id=user.id, action="login.register", target=external_id))
    else:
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
