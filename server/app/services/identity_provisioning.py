"""外部身份落库：把 IdP 身份对应到平台用户。

规则：
- 先按 provider + external_id 找已绑定账号；
- 再按工号属性匹配管理员预先建好的账号（企微 userid 通常就是工号）；
- 都没有时，仅在开启 SSO_JIT 的情况下自动建号；
- 角色在自动建号时按 SSO_ROLE_MAP / SSO_DEFAULT_ROLE 决定，之后完全归平台管理。
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.identity.base import ExternalIdentity
from app.models import Department, Role, User, UserAttribute, UserRole


class ProvisioningError(RuntimeError):
    """无法把外部身份对应到平台账号。"""


async def resolve_or_provision(
    db: AsyncSession, identity: ExternalIdentity, settings: Settings
) -> User:
    user = await _find_user(db, identity)
    if user is not None:
        await _sync_profile(db, user, identity)
        return user
    if not settings.sso_jit:
        raise ProvisioningError("账号未开通，请联系管理员")
    return await _create_user(db, identity, settings)


async def _find_user(db: AsyncSession, identity: ExternalIdentity) -> User | None:
    bound = await db.scalar(
        select(User).where(User.external_id == f"{identity.provider}:{identity.external_id}")
    )
    if bound is not None:
        return bound

    candidates = _employee_id_candidates(identity)
    if not candidates:
        return None
    user_id = await db.scalar(
        select(UserAttribute.user_id)
        .where(
            UserAttribute.attr_key == "employee_id",
            UserAttribute.attr_value.in_(candidates),
        )
        .limit(1)
    )
    if user_id is None:
        return None
    return await db.get(User, user_id)


def _employee_id_candidates(identity: ExternalIdentity) -> list[str]:
    """工号候选：userid 与别名都试一次，避免假设 userid 就是工号。"""
    values = [identity.attributes.get("employee_id"), identity.attributes.get("alias")]
    return [value.strip() for value in values if value and value.strip()]


async def _create_user(db: AsyncSession, identity: ExternalIdentity, settings: Settings) -> User:
    user = User(
        external_id=f"{identity.provider}:{identity.external_id}",
        auth_provider=identity.provider,
        name=identity.name,
        department=identity.department,
        password_hash=None,
    )
    db.add(user)
    await db.flush()

    role_code = _pick_role(identity, settings)
    role = await db.scalar(select(Role).where(Role.code == role_code))
    if role is None:
        role = await db.scalar(select(Role).where(Role.code == "viewer"))
    if role is not None:
        db.add(UserRole(user_id=user.id, role_id=role.id))

    db.add(
        UserAttribute(
            user_id=user.id, attr_key="employee_id", attr_value=_preferred_employee_id(identity)
        )
    )
    email = (identity.attributes.get("email") or "").strip()
    if email:
        db.add(UserAttribute(user_id=user.id, attr_key="email", attr_value=email))

    # 外部部门映射不到部门字典时不写 org_code（宁可缺省，也不默认给全量数据）
    if identity.department:
        dept = await db.scalar(select(Department).where(Department.name == identity.department))
        if dept is not None:
            db.add(UserAttribute(user_id=user.id, attr_key="org_code", attr_value=dept.code))
        else:
            print(f"[WARN] 外部部门「{identity.department}」未在部门字典中，未写入 org_code")
    return user


def _preferred_employee_id(identity: ExternalIdentity) -> str:
    """工号优先取别名（常被配置成工号），没有再退回企微 userid。"""
    alias = (identity.attributes.get("alias") or "").strip()
    return alias or (identity.attributes.get("employee_id") or identity.external_id).strip()


async def _sync_profile(db: AsyncSession, user: User, identity: ExternalIdentity) -> None:
    """老账号每次 SSO 登录都刷新资料：企微里改姓名、调部门要能跟上。"""
    if identity.name and identity.name != user.name:
        user.name = identity.name
    if identity.department and identity.department != user.department:
        user.department = identity.department

    rows = (await db.scalars(select(UserAttribute).where(UserAttribute.user_id == user.id))).all()
    attrs = {row.attr_key: row for row in rows}

    def upsert(key: str, value: str) -> None:
        value = value.strip()
        if not value:
            return
        row = attrs.get(key)
        if row is None:
            attrs[key] = UserAttribute(user_id=user.id, attr_key=key, attr_value=value)
            db.add(attrs[key])
        elif row.attr_value != value:
            row.attr_value = value

    # 管理员手工设置的工号优先保留，缺失时才按企微补齐
    if "employee_id" not in attrs:
        upsert("employee_id", _preferred_employee_id(identity))
    upsert("email", identity.attributes.get("email", ""))

    if identity.department:
        dept = await db.scalar(select(Department).where(Department.name == identity.department))
        if dept is not None:
            upsert("org_code", dept.code)
        else:
            print(f"[WARN] 外部部门「{identity.department}」未在部门字典中，保留原 org_code")


def _pick_role(identity: ExternalIdentity, settings: Settings) -> str:
    mapping: dict[str, str] = {}
    if settings.sso_role_map:
        try:
            loaded = json.loads(settings.sso_role_map)
            if isinstance(loaded, dict):
                mapping = {str(key): str(value) for key, value in loaded.items()}
        except ValueError:
            mapping = {}
    candidates = [identity.attributes.get("wecom_department_id", ""), identity.department or ""]
    for key in candidates:
        if key and key in mapping:
            return mapping[key]
    return settings.sso_default_role or "viewer"
