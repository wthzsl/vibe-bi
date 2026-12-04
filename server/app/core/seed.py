"""种子数据：内置角色（viewer/developer/admin），幂等写入。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.passwords import hash_password
from app.models import Role, User, UserAttribute, UserRole

DEFAULT_ROLES = [
    ("viewer", "业务用户"),
    ("developer", "报表工程师"),
    ("admin", "平台管理员"),
]


async def ensure_seed_roles(db: AsyncSession) -> None:
    existing = set((await db.scalars(select(Role.code))).all())
    for code, name in DEFAULT_ROLES:
        if code not in existing:
            db.add(Role(code=code, name=name))
    await db.commit()


async def ensure_dev_admin(db: AsyncSession, username: str, password: str = "") -> None:
    """开发便利账号：本地登录同名用户可直接拿到 admin（生产不调用）。

    密码仅在该账号尚未设置密码时写入，避免重启覆盖管理员自己改过的密码。
    """
    external_id = f"mock:{username}"
    user = await db.scalar(select(User).where(User.external_id == external_id))
    if user is None:
        user = User(external_id=external_id, name=username)
        db.add(user)
        await db.flush()

    if password and not user.password_hash:
        user.password_hash = hash_password(password)

    admin = await db.scalar(select(Role).where(Role.code == "admin"))
    if admin is None:
        return
    linked = await db.scalar(
        select(UserRole).where(UserRole.user_id == user.id, UserRole.role_id == admin.id)
    )
    if linked is None:
        db.add(UserRole(user_id=user.id, role_id=admin.id))

    # 开发管理员默认可见全部行（行级过滤属性 ALL 即豁免），否则示例报表查不出数
    existing_attr = await db.scalar(
        select(UserAttribute).where(
            UserAttribute.user_id == user.id, UserAttribute.attr_key == "org_code"
        )
    )
    if existing_attr is None:
        db.add(UserAttribute(user_id=user.id, attr_key="org_code", attr_value="ALL"))
    await db.commit()
