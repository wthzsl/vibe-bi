"""种子数据：内置角色（viewer/developer/admin），幂等写入。"""

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.passwords import hash_password
from app.core.roles import ROLE_PRIORITY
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


async def ensure_single_role(db: AsyncSession) -> None:
    """一人一角色：存量多角色收敛为最高（管理 > 开发 > 查看）。幂等，每次启动可跑。"""
    rows = await db.execute(
        select(UserRole.user_id, UserRole.role_id, Role.code).join(
            Role, Role.id == UserRole.role_id
        )
    )
    by_user: dict[int, list[tuple[int, str]]] = {}
    for user_id, role_id, code in rows.all():
        by_user.setdefault(user_id, []).append((role_id, code))

    changed = False
    for user_id, entries in by_user.items():
        if len(entries) <= 1:
            continue
        keep_role_id = min(
            entries, key=lambda item: ROLE_PRIORITY.get(item[1], len(ROLE_PRIORITY))
        )[0]
        await db.execute(
            delete(UserRole).where(UserRole.user_id == user_id, UserRole.role_id != keep_role_id)
        )
        changed = True
    if changed:
        await db.commit()


async def ensure_dev_admin(db: AsyncSession, employee_id: str, password: str = "") -> None:
    """开发便利账号：本地用该工号登录可直接拿到 admin（生产不调用）。

    密码仅在该账号尚未设置密码时写入，避免重启覆盖管理员自己改过的密码。
    """
    external_id = f"mock:{employee_id}"
    user = await db.scalar(select(User).where(User.external_id == external_id))
    if user is None:
        user = User(external_id=external_id, name=employee_id)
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

    # 开发管理员默认可见全部行（行级过滤属性 ALL 即豁免），否则示例报表查不出数；
    # 工号即登录名，同时补成属性，可见范围/行级过滤按它匹配
    for key, value in (("org_code", "ALL"), ("employee_id", employee_id)):
        exists = await db.scalar(
            select(UserAttribute).where(
                UserAttribute.user_id == user.id, UserAttribute.attr_key == key
            )
        )
        if exists is None:
            db.add(UserAttribute(user_id=user.id, attr_key=key, attr_value=value))
    await db.commit()
