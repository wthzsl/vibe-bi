"""用户组：管理端维护组与成员，开发者/管理员在报表可见范围里选组授权。"""

from __future__ import annotations

import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.db import get_db
from app.models import AuditLog, DashboardVisibility, User, UserGroup, UserGroupMember
from app.schemas.user import GroupItem, GroupOption, GroupPayload
from app.services import user_directory

router = APIRouter(prefix="/api/groups", tags=["groups"])
admin_router = APIRouter(prefix="/api/admin/groups", tags=["groups"])

picker_only = require_roles("developer", "admin")
admin_only = require_roles("admin")


async def _get_group_or_404(db: AsyncSession, group_id: int) -> UserGroup:
    group = await db.get(UserGroup, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户组不存在")
    return group


async def _clean_name(db: AsyncSession, name: str, exclude_id: int | None = None) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户组名称不能为空")
    stmt = select(UserGroup.id).where(UserGroup.name == cleaned)
    if exclude_id is not None:
        stmt = stmt.where(UserGroup.id != exclude_id)
    if await db.scalar(stmt) is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户组名称已存在")
    return cleaned


async def _clean_member_ids(db: AsyncSession, user_ids: list[int]) -> list[int]:
    deduped = list(dict.fromkeys(user_ids))
    if not deduped:
        return []
    existing = set((await db.scalars(select(User.id).where(User.id.in_(deduped)))).all())
    missing = [str(uid) for uid in deduped if uid not in existing]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"用户不存在: {', '.join(missing)}"
        )
    return deduped


async def _group_item(db: AsyncSession, group: UserGroup, user_ids: list[int]) -> GroupItem:
    members = await user_directory.list_user_options(db, user_ids)
    return GroupItem(id=group.id, name=group.name, member_count=len(members), members=members)


@router.get("", response_model=list[GroupOption])
async def list_group_options(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(picker_only),
) -> list[GroupOption]:
    """选组用的精简列表（组名 + 人数），供可见范围弹窗选择用户组。"""
    rows = (
        await db.execute(
            select(UserGroup.id, UserGroup.name, func.count(UserGroupMember.user_id))
            .outerjoin(UserGroupMember, UserGroupMember.group_id == UserGroup.id)
            .group_by(UserGroup.id, UserGroup.name)
            .order_by(UserGroup.name, UserGroup.id)
        )
    ).all()
    return [GroupOption(id=gid, name=name, member_count=count) for gid, name, count in rows]


@admin_router.get("", response_model=list[GroupItem])
async def list_groups(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> list[GroupItem]:
    """管理端用户组列表：带成员明细，供编辑回显。"""
    groups = (await db.scalars(select(UserGroup).order_by(UserGroup.name, UserGroup.id))).all()
    member_ids: dict[int, list[int]] = {}
    if groups:
        rows = (
            await db.execute(
                select(UserGroupMember.group_id, UserGroupMember.user_id).where(
                    UserGroupMember.group_id.in_([group.id for group in groups])
                )
            )
        ).all()
        for group_id, user_id in rows:
            member_ids.setdefault(group_id, []).append(user_id)
    items: list[GroupItem] = []
    for group in groups:
        items.append(await _group_item(db, group, member_ids.get(group.id, [])))
    return items


@admin_router.post("", response_model=GroupItem, status_code=status.HTTP_201_CREATED)
async def create_group(
    payload: GroupPayload,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> GroupItem:
    name = await _clean_name(db, payload.name)
    user_ids = await _clean_member_ids(db, payload.user_ids)
    group = UserGroup(code=f"group-{uuid4().hex[:12]}", name=name)
    db.add(group)
    await db.flush()
    for user_id in user_ids:
        db.add(UserGroupMember(group_id=group.id, user_id=user_id))
    db.add(
        AuditLog(
            user_id=operator.id,
            action="group.create",
            target=str(group.id),
            detail=json.dumps({"name": name, "members": len(user_ids)}, ensure_ascii=False),
        )
    )
    await db.commit()
    return await _group_item(db, group, user_ids)


@admin_router.put("/{group_id}", response_model=GroupItem)
async def update_group(
    group_id: int,
    payload: GroupPayload,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> GroupItem:
    """改名与全量替换成员；已授予该组的报表可见范围继续有效（按组 id 判定）。"""
    group = await _get_group_or_404(db, group_id)
    name = await _clean_name(db, payload.name, exclude_id=group_id)
    user_ids = await _clean_member_ids(db, payload.user_ids)
    group.name = name
    await db.execute(delete(UserGroupMember).where(UserGroupMember.group_id == group_id))
    for user_id in user_ids:
        db.add(UserGroupMember(group_id=group_id, user_id=user_id))
    db.add(
        AuditLog(
            user_id=operator.id,
            action="group.update",
            target=str(group_id),
            detail=json.dumps({"name": name, "members": len(user_ids)}, ensure_ascii=False),
        )
    )
    await db.commit()
    return await _group_item(db, group, user_ids)


@admin_router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(
    group_id: int,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> None:
    """删除用户组，并清掉指向该组的报表可见范围授权，避免悬空授权。"""
    group = await _get_group_or_404(db, group_id)
    name = group.name
    await db.execute(delete(UserGroupMember).where(UserGroupMember.group_id == group_id))
    await db.execute(
        delete(DashboardVisibility).where(
            DashboardVisibility.subject_type == "group",
            DashboardVisibility.subject_value == str(group_id),
        )
    )
    await db.delete(group)
    db.add(
        AuditLog(
            user_id=operator.id,
            action="group.delete",
            target=str(group_id),
            detail=name,
        )
    )
    await db.commit()
