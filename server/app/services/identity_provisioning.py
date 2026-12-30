"""外部身份落库：把 IdP 身份对应到平台用户。

规则：
- 先按 provider + external_id 找已绑定账号；
- 再按工号属性匹配管理员预先建好的账号（企微 userid 通常就是工号）；
- 都没有时，仅在开启 SSO_JIT 的情况下自动建号；
- 角色在自动建号时按 SSO_ROLE_MAP / SSO_DEFAULT_ROLE 决定，之后完全归平台管理。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.identity.base import ExternalIdentity
from app.models import Department, Role, User, UserAttribute, UserRole

# 批量导入的账号统一给业务用户，之后由管理员在平台内调整
IMPORT_ROLE = "viewer"


class ProvisioningError(RuntimeError):
    """无法把外部身份对应到平台账号。"""


@dataclass
class ImportSummary:
    members: int = 0
    created: int = 0
    skipped: int = 0


async def import_identities(
    db: AsyncSession,
    identities: list[ExternalIdentity],
    settings: Settings,
    *,
    dry_run: bool = False,
) -> ImportSummary:
    """全量导入外部通讯录：已存在的（已绑定或工号已匹配）跳过，只建缺的。"""
    summary = ImportSummary(members=len(identities))
    seen: set[str] = set()
    for identity in identities:
        key = f"{identity.provider}:{identity.external_id}"
        if key in seen or await _find_user(db, identity) is not None:
            summary.skipped += 1
            continue
        seen.add(key)
        summary.created += 1
        if not dry_run:
            await _create_user(db, identity, settings, role_override=IMPORT_ROLE)
    if not dry_run:
        await db.commit()
    return summary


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
    """企微账号即工号，只按 userid 匹配。"""
    value = (identity.attributes.get("employee_id") or identity.external_id).strip()
    return [value] if value else []


async def _create_user(
    db: AsyncSession,
    identity: ExternalIdentity,
    settings: Settings,
    *,
    role_override: str | None = None,
) -> User:
    user = User(
        external_id=f"{identity.provider}:{identity.external_id}",
        auth_provider=identity.provider,
        name=identity.name,
        department=identity.department,
        password_hash=None,
    )
    db.add(user)
    await db.flush()

    role_code = role_override or _pick_role(identity, settings)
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
    """企微账号即工号，直接用 userid。"""
    return (identity.attributes.get("employee_id") or identity.external_id).strip()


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
