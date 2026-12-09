"""用户属性解析：账号资料（姓名/部门）与 user_attributes 表合并成一份属性视图。

可见范围判定与行级过滤都读这一份，避免"姓名在 users 表、部门在 users 表、
工号/组织在属性表"三处各查各的。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserAttribute


async def load_user_attributes(db: AsyncSession, user: User) -> dict[str, str]:
    rows = await db.scalars(select(UserAttribute).where(UserAttribute.user_id == user.id))
    attrs = {a.attr_key: a.attr_value for a in rows.all()}
    attrs.setdefault("name", user.name)
    if user.department:
        attrs.setdefault("department", user.department)
    return attrs
