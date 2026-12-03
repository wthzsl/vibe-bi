"""管理接口：用户列表、角色分配、用户属性维护、审计查询（仅 admin）。"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.db import get_db
from app.models import AuditLog, Role, User, UserAttribute, UserRole
from app.schemas.user import (
    RoleItem,
    UpdateAttributesRequest,
    UpdateRolesRequest,
    UserListItem,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

admin_only = require_roles("admin")


class AuditItem(BaseModel):
    id: int
    user_id: int | None = None
    action: str
    target: str | None = None
    detail: str | None = None
    created_at: str | None = None


async def _role_map(db: AsyncSession) -> dict[int, list[str]]:
    rows = await db.execute(
        select(UserRole.user_id, Role.code).join(Role, Role.id == UserRole.role_id)
    )
    mapping: dict[int, list[str]] = {}
    for user_id, code in rows.all():
        mapping.setdefault(user_id, []).append(code)
    return mapping


def _to_item(user: User, roles: list[str]) -> UserListItem:
    return UserListItem(
        id=user.id,
        name=user.name,
        external_id=user.external_id,
        department=user.department,
        status=user.status,
        roles=sorted(roles),
    )


@router.get("/users", response_model=list[UserListItem])
async def list_users(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> list[UserListItem]:
    users = (await db.scalars(select(User).order_by(User.id))).all()
    mapping = await _role_map(db)
    return [_to_item(u, mapping.get(u.id, [])) for u in users]


@router.get("/roles", response_model=list[RoleItem])
async def list_roles(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> list[RoleItem]:
    roles = (await db.scalars(select(Role).order_by(Role.id))).all()
    return [RoleItem(id=r.id, code=r.code, name=r.name) for r in roles]


async def _get_user_or_404(db: AsyncSession, user_id: int) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return user


@router.patch("/users/{user_id}/roles", response_model=UserListItem)
async def update_roles(
    user_id: int,
    payload: UpdateRolesRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> UserListItem:
    user = await _get_user_or_404(db, user_id)

    roles = (await db.scalars(select(Role).where(Role.code.in_(payload.roles)))).all()
    found = {r.code for r in roles}
    missing = set(payload.roles) - found
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"角色不存在: {sorted(missing)}",
        )

    await db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    for role in roles:
        db.add(UserRole(user_id=user_id, role_id=role.id))
    db.add(
        AuditLog(
            user_id=operator.id,
            action="user.update_roles",
            target=str(user_id),
            detail=",".join(sorted(found)),
        )
    )
    await db.commit()
    return _to_item(user, sorted(found))


@router.get("/audit", response_model=list[AuditItem])
async def list_audit(
    limit: int = Query(default=50, ge=1, le=200),
    action: str | None = Query(default=None, max_length=64),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> list[AuditItem]:
    """审计流水：按 id 倒序，可按 action 前缀过滤。"""
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    rows = (await db.scalars(stmt)).all()
    return [
        AuditItem(
            id=row.id,
            user_id=row.user_id,
            action=row.action,
            target=row.target,
            detail=row.detail,
            created_at=row.created_at.isoformat() if row.created_at else None,
        )
        for row in rows
    ]


@router.put("/users/{user_id}/attributes", response_model=dict)
async def update_attributes(
    user_id: int,
    payload: UpdateAttributesRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """全量替换用户属性：行级权限注入的依据。"""
    await _get_user_or_404(db, user_id)

    await db.execute(delete(UserAttribute).where(UserAttribute.user_id == user_id))
    for key, value in payload.attributes.items():
        db.add(UserAttribute(user_id=user_id, attr_key=key, attr_value=value))
    db.add(
        AuditLog(
            user_id=operator.id,
            action="user.update_attributes",
            target=str(user_id),
            detail=str(sorted(payload.attributes)),
        )
    )
    await db.commit()
    return {"user_id": user_id, "attributes": payload.attributes}
