"""用户目录：可见范围选人用的搜索与展示字段。"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, User, UserAttribute, UserRole
from app.schemas.user import UserOption


def _employee_id(user: User, attr_value: str | None) -> str:
    if attr_value:
        return attr_value
    return user.external_id.split(":", 1)[-1]


async def _load_employee_ids(db: AsyncSession, user_ids: list[int]) -> dict[int, str]:
    if not user_ids:
        return {}
    rows = (
        await db.execute(
            select(UserAttribute.user_id, UserAttribute.attr_value).where(
                UserAttribute.user_id.in_(user_ids),
                UserAttribute.attr_key == "employee_id",
            )
        )
    ).all()
    return dict(rows)


def _to_option(user: User, attr_value: str | None) -> UserOption:
    return UserOption(
        id=user.id,
        name=user.name,
        employee_id=_employee_id(user, attr_value),
        department=user.department,
    )


async def list_user_options(db: AsyncSession, user_ids: list[int]) -> list[UserOption]:
    if not user_ids:
        return []
    users = (
        await db.scalars(select(User).where(User.id.in_(user_ids)).order_by(User.name, User.id))
    ).all()
    employee_ids = await _load_employee_ids(db, [u.id for u in users])
    return [_to_option(u, employee_ids.get(u.id)) for u in users]


async def search_user_options(
    db: AsyncSession, query: str, limit: int = 30, *, developer_only: bool = False
) -> list[UserOption]:
    stmt = select(User).where(User.status == "active")
    if developer_only:
        developer_ids = (
            select(UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.code.in_(("developer", "admin")))
        )
        stmt = stmt.where(User.id.in_(developer_ids))
    term = query.strip()
    if term:
        like = f"%{term}%"
        attr_match = select(UserAttribute.user_id).where(
            UserAttribute.attr_key == "employee_id",
            UserAttribute.attr_value.ilike(like),
        )
        stmt = stmt.where(
            or_(
                User.name.ilike(like),
                User.external_id.ilike(like),
                User.department.ilike(like),
                User.id.in_(attr_match),
            )
        )
    users = (await db.scalars(stmt.order_by(User.name, User.id).limit(limit))).all()
    employee_ids = await _load_employee_ids(db, [u.id for u in users])
    return [_to_option(u, employee_ids.get(u.id)) for u in users]
