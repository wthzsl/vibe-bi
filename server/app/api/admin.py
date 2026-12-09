"""管理接口：用户列表、角色分配、用户属性维护、审计查询（仅 admin）。"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.db import get_db
from app.core.passwords import hash_password
from app.core.roles import ROLE_PRIORITY
from app.models import (
    AuditLog,
    Dashboard,
    DashboardVersion,
    Role,
    Share,
    User,
    UserAttribute,
    UserRole,
    UserToken,
)
from app.schemas.user import (
    CreateUserRequest,
    ResetPasswordRequest,
    RoleItem,
    UpdateAttributesRequest,
    UpdateRoleRequest,
    UpdateUserRequest,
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


def _to_item(
    user: User, roles: list[str], attributes: dict[str, str] | None = None
) -> UserListItem:
    return UserListItem(
        id=user.id,
        name=user.name,
        external_id=user.external_id,
        department=user.department,
        status=user.status,
        roles=sorted(roles),
        attributes=attributes or {},
    )


async def _attr_map(
    db: AsyncSession, user_ids: list[int] | None = None
) -> dict[int, dict[str, str]]:
    stmt = select(UserAttribute.user_id, UserAttribute.attr_key, UserAttribute.attr_value)
    if user_ids is not None:
        stmt = stmt.where(UserAttribute.user_id.in_(user_ids))
    mapping: dict[int, dict[str, str]] = {}
    for user_id, key, value in (await db.execute(stmt)).all():
        mapping.setdefault(user_id, {})[key] = value
    return mapping


@router.get("/users", response_model=list[UserListItem])
async def list_users(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> list[UserListItem]:
    users = (await db.scalars(select(User).order_by(User.id))).all()
    mapping = await _role_map(db)
    attrs = await _attr_map(db, [u.id for u in users])
    return [_to_item(u, mapping.get(u.id, []), attrs.get(u.id)) for u in users]


@router.post("/users", response_model=UserListItem, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: CreateUserRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> UserListItem:
    """管理员建号：工号即登录名，外部 ID 统一用 mock:<工号> 前缀（与本地登录一致）。"""
    employee_id = payload.employee_id.strip()
    if not employee_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="工号不能为空")
    external_id = f"mock:{employee_id}"
    existing = await db.scalar(select(User).where(User.external_id == external_id))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="工号已存在")

    role = await db.scalar(select(Role).where(Role.code == payload.role))
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"角色不存在: {payload.role}",
        )

    user = User(
        external_id=external_id,
        name=payload.name or employee_id,
        department=payload.department,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    await db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id))
    # 建号即写入数据范围：缺省 ALL，否则带行级过滤的报表一打开就会被拒；
    # 工号既是登录名也是属性，行级过滤/可见范围都按它匹配
    scope = (payload.data_scope or "").strip() or "ALL"
    attributes = {"org_code": scope, "employee_id": employee_id}
    for key, value in attributes.items():
        db.add(UserAttribute(user_id=user.id, attr_key=key, attr_value=value))
    db.add(
        AuditLog(
            user_id=operator.id,
            action="user.create",
            target=external_id,
            detail=role.code,
        )
    )
    await db.commit()
    return _to_item(user, [role.code], attributes)


@router.patch("/users/{user_id}", response_model=UserListItem)
async def update_user(
    user_id: int,
    payload: UpdateUserRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> UserListItem:
    """更改用户资料：姓名、部门、工号（至少提交一项）；改工号会同步登录名。"""
    changed = payload.model_dump(exclude_unset=True)
    employee_id = changed.pop("employee_id", None)
    if not changed and employee_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="没有要修改的字段")

    user = await _get_user_or_404(db, user_id)
    for field, value in changed.items():
        setattr(user, field, value)

    if employee_id is not None:
        value = employee_id.strip()
        if not value:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="工号不能为空")
        new_external = f"mock:{value}"
        conflict = await db.scalar(
            select(User).where(User.external_id == new_external, User.id != user_id)
        )
        if conflict is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="工号已被占用")
        # 工号即登录名：同步外部 ID，改完后旧工号不能再登录
        user.external_id = new_external
        attr = await db.scalar(
            select(UserAttribute).where(
                UserAttribute.user_id == user_id, UserAttribute.attr_key == "employee_id"
            )
        )
        if attr is not None:
            attr.attr_value = value
        else:
            db.add(UserAttribute(user_id=user_id, attr_key="employee_id", attr_value=value))
        changed["employee_id"] = value

    db.add(
        AuditLog(
            user_id=operator.id,
            action="user.update",
            target=str(user_id),
            detail=",".join(sorted(changed)),
        )
    )
    await db.commit()
    mapping = await _role_map(db)
    attrs = await _attr_map(db, [user_id])
    return _to_item(user, mapping.get(user.id, []), attrs.get(user_id))


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> None:
    """删除用户：登录态与令牌即刻失效；报表与分享保留，归属人置空。"""
    if user_id == operator.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能删除自己")

    user = await _get_user_or_404(db, user_id)
    await db.execute(update(Dashboard).where(Dashboard.owner_id == user_id).values(owner_id=None))
    await db.execute(
        update(DashboardVersion)
        .where(DashboardVersion.created_by == user_id)
        .values(created_by=None)
    )
    await db.execute(update(Share).where(Share.created_by == user_id).values(created_by=None))
    # 关系表按库无关地清干净（SQLite 开发库未必开外键约束）
    await db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    await db.execute(delete(UserAttribute).where(UserAttribute.user_id == user_id))
    await db.execute(delete(UserToken).where(UserToken.user_id == user_id))
    external_id = user.external_id
    await db.delete(user)
    db.add(
        AuditLog(
            user_id=operator.id,
            action="user.delete",
            target=str(user_id),
            detail=external_id,
        )
    )
    await db.commit()


@router.patch("/users/{user_id}/password", response_model=UserListItem)
async def reset_password(
    user_id: int,
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> UserListItem:
    user = await _get_user_or_404(db, user_id)
    user.password_hash = hash_password(payload.password)
    db.add(
        AuditLog(
            user_id=operator.id,
            action="user.reset_password",
            target=str(user_id),
        )
    )
    await db.commit()
    mapping = await _role_map(db)
    return _to_item(user, mapping.get(user.id, []))


@router.get("/roles", response_model=list[RoleItem])
async def list_roles(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> list[RoleItem]:
    """按层级返回角色：管理 > 开发 > 查看。"""
    roles = (await db.scalars(select(Role))).all()
    ordered = sorted(roles, key=lambda r: ROLE_PRIORITY.get(r.code, len(ROLE_PRIORITY)))
    return [RoleItem(id=r.id, code=r.code, name=r.name) for r in ordered]


async def _get_user_or_404(db: AsyncSession, user_id: int) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return user


@router.patch("/users/{user_id}/roles", response_model=UserListItem)
async def update_role(
    user_id: int,
    payload: UpdateRoleRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> UserListItem:
    """改角色：一人一个角色，直接替换（管理 > 开发 > 查看）。"""
    user = await _get_user_or_404(db, user_id)

    role = await db.scalar(select(Role).where(Role.code == payload.role))
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"角色不存在: {payload.role}",
        )

    await db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    db.add(UserRole(user_id=user_id, role_id=role.id))
    db.add(
        AuditLog(
            user_id=operator.id,
            action="user.update_roles",
            target=str(user_id),
            detail=role.code,
        )
    )
    await db.commit()
    return _to_item(user, [role.code])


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
