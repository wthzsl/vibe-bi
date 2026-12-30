"""报表资产的领域逻辑：配置校验、可见范围判定、版本快照与上下线。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import (
    AuditLog,
    Dashboard,
    DashboardVersion,
    DashboardVisibility,
    User,
    UserGroup,
    UserGroupMember,
)
from app.schemas.dashboard import DashboardConfig
from app.services import connections, data_assets
from app.services.user_attrs import load_user_attributes
from app.services.validator import QueryValidationError, validate_sql_template

# 可见范围里用户组的传输前缀：targets 传 "group:<id>" 表示整组授权（库里按 subject_type=group 存）
GROUP_TARGET_PREFIX = "group:"


class DashboardPermissionError(PermissionError):
    """无权限访问该报表，对外 403。"""


class DashboardConfigError(ValueError):
    """配置不合法，对外 400。"""


class DashboardNameConflictError(DashboardConfigError):
    """报表名称已被未删除的报表占用，对外 409。"""


async def ensure_name_available(
    db: AsyncSession, name: str, *, exclude_id: int | None = None
) -> None:
    """报表名称唯一：已删除（archived）的不算在内。"""
    stmt = select(Dashboard.id).where(Dashboard.name == name, Dashboard.status != "archived")
    if exclude_id is not None:
        stmt = stmt.where(Dashboard.id != exclude_id)
    if await db.scalar(stmt) is not None:
        raise DashboardNameConflictError(f"报表名称「{name}」已存在，请换一个名称")


def validate_config(config: DashboardConfig) -> None:
    """保存期校验：每条 SQL 通过模板校验（表/列权限由 Doris 只读账号负责）。"""
    fields = {rf.field for rf in config.row_filters}
    for query_id, query in config.queries.items():
        try:
            validate_sql_template(
                sql_template=query.sql,
                declared_params=query.params,
                declared_row_fields=fields,
            )
        except QueryValidationError as exc:
            raise DashboardConfigError(f"query {query_id}: {exc}") from exc


async def validate_config_connections(db: AsyncSession, config: DashboardConfig) -> None:
    """保存期连接校验：显式写了 connection 的查询，连接必须存在且启用。"""
    for query_id, query in config.queries.items():
        if not query.connection:
            continue
        conn = await connections.get_connection(db, query.connection)
        if conn is None:
            raise DashboardConfigError(f"query {query_id}: 数据连接不存在: {query.connection}")
        if not conn.enabled:
            raise DashboardConfigError(f"query {query_id}: 数据连接已停用: {query.connection}")


async def validate_config_scope(
    db: AsyncSession,
    config: DashboardConfig,
    user: User,
    role_codes: set[str] | frozenset[str],
) -> None:
    """保存期数据域校验：SQL 引用的表必须都在作者的业务域授权范围内（按各自连接解析表名）。"""
    for query_id, query in config.queries.items():
        try:
            connection = await connections.resolve(db, query.connection)
        except connections.ConnectionError as exc:
            raise DashboardConfigError(f"query {query_id}: {exc}") from exc
        if "admin" in role_codes:
            continue
        try:
            await data_assets.check_sql_allowed(
                db, user, role_codes, query.sql, connection=connection
            )
        except (data_assets.TableParseError, data_assets.DataScopeError) as exc:
            raise DashboardConfigError(f"query {query_id}: {exc}") from exc


async def can_view(
    db: AsyncSession, dashboard: Dashboard, user: User, role_codes: set[str]
) -> bool:
    """可见性判定：管理员全通；作者全通；其他人看已上线 + 授权明细。

    已下线（offline）的报表只对 developer 角色可见（便于排障与捞回），业务用户完全隐身；
    上线/下线只由显式操作切换，保存新版本不改变状态。
    """
    if "admin" in role_codes or dashboard.owner_id == user.id:
        return True
    # 已归档 = 软删除，对其他人彻底隐身；作者与管理员仍能访问以便恢复
    if dashboard.status == "archived":
        return False
    # 已下线：保留当前版本供开发者预览，业务用户不可见
    if dashboard.status == "offline":
        return "developer" in role_codes
    # 防御历史数据：没有版本快照就对外隐身
    if dashboard.current_version_id is None:
        return False
    if "developer" in role_codes:
        return True
    if dashboard.visibility_scope == "all":
        return True
    rows = await db.scalars(
        select(DashboardVisibility).where(DashboardVisibility.dashboard_id == dashboard.id)
    )
    # 可见范围按用户属性判定：角色、部门、工号、姓名（不再按登录账号）
    attrs = await load_user_attributes(db, user)
    group_ids: set[int] | None = None
    for row in rows.all():
        if row.subject_type == "role" and row.subject_value in role_codes:
            return True
        if row.subject_type in {
            "department",
            "employee_id",
            "name",
        } and row.subject_value == attrs.get(row.subject_type):
            return True
        if row.subject_type == "group":
            if group_ids is None:
                group_ids = set(
                    (
                        await db.scalars(
                            select(UserGroupMember.group_id).where(
                                UserGroupMember.user_id == user.id
                            )
                        )
                    ).all()
                )
            if row.subject_value.isdigit() and int(row.subject_value) in group_ids:
                return True
        # 兼容历史按用户 id 授权的行（界面已不再提供该授权方式）
        if row.subject_type == "user" and row.subject_value == str(user.id):
            return True
    return False


def ensure_can_edit(dashboard: Dashboard, user: User, role_codes: set[str]) -> None:
    if "admin" in role_codes or dashboard.owner_id == user.id:
        return
    raise DashboardPermissionError("只有作者或管理员可以修改该报表")


async def current_version(db: AsyncSession, dashboard: Dashboard) -> DashboardVersion | None:
    if not dashboard.current_version_id:
        return None
    return await db.get(DashboardVersion, dashboard.current_version_id)


async def latest_version(db: AsyncSession, dashboard_id: int) -> DashboardVersion | None:
    return await db.scalar(
        select(DashboardVersion)
        .where(DashboardVersion.dashboard_id == dashboard_id)
        .order_by(DashboardVersion.version.desc())
        .limit(1)
    )


async def create_version(
    db: AsyncSession,
    dashboard: Dashboard,
    config: DashboardConfig,
    user: User,
    note: str | None,
    asset_html: str | None = None,
) -> DashboardVersion:
    """保存新版本：追加快照、把当前版本指针指向它，上下线状态保持不变。

    已上线的报表保存后立即用新版本对外提供，中间没有不可见窗口；
    未上线的报表保存后仍是下线，上线需要显式点「上线」。
    版本号单调递增，保存后按留存策略裁剪更早的快照。
    """
    max_version = await db.scalar(
        select(func.max(DashboardVersion.version)).where(
            DashboardVersion.dashboard_id == dashboard.id
        )
    )
    await ensure_name_available(db, config.name or dashboard.name, exclude_id=dashboard.id)
    version = DashboardVersion(
        dashboard_id=dashboard.id,
        version=(max_version or 0) + 1,
        config_json=json.dumps(config.model_dump(mode="json"), ensure_ascii=False),
        asset_html=asset_html,
        note=note,
        created_by=user.id,
    )
    db.add(version)
    await db.flush()
    dashboard.current_version_id = version.id
    dashboard.name = config.name or dashboard.name
    await prune_versions(db, dashboard)
    return version


async def prune_versions(db: AsyncSession, dashboard: Dashboard) -> list[int]:
    """版本裁剪：单条报表只留最近 N 个快照（含当前版本），更早的物理删除。

    当前版本始终保留：即使留存数很小也只从历史里挤掉名额，避免把正在用的版本删掉。
    N <= 0 表示不裁剪。
    """
    keep = get_settings().version_retention
    if keep <= 0:
        return []
    rows = (
        await db.scalars(
            select(DashboardVersion)
            .where(DashboardVersion.dashboard_id == dashboard.id)
            .order_by(DashboardVersion.version.desc())
        )
    ).all()
    current_id = dashboard.current_version_id
    # 候选历史按版本号从新到旧；当前版本必留，因此历史只留 keep-1 个名额
    history = [row for row in rows if row.id != current_id]
    doomed = history[keep - (1 if current_id else 0) :]
    if not doomed:
        return []
    await db.execute(
        delete(DashboardVersion).where(DashboardVersion.id.in_([r.id for r in doomed]))
    )
    pruned = [r.version for r in doomed]
    db.add(
        AuditLog(
            user_id=None,
            action="dashboard.prune_versions",
            target=dashboard.report_key,
            detail=json.dumps({"keep": keep, "pruned": pruned}, ensure_ascii=False),
        )
    )
    return pruned


async def set_status(
    db: AsyncSession,
    dashboard: Dashboard,
    status: str,
    operator: User,
    note: str | None = None,
) -> str:
    """改状态（上线 / 下线 / 归档删除），返回变更前状态。

    上线与下线都必须已有保存过的版本（指针非空）：没保存过就没有可展示的内容。
    """
    if status in {"active", "offline"} and dashboard.current_version_id is None:
        raise DashboardConfigError("报表还没有保存版本，请先保存版本再上线/下线")
    previous = dashboard.status
    if previous == "archived" and status != "archived":
        await ensure_name_available(db, dashboard.name, exclude_id=dashboard.id)
    dashboard.status = status
    db.add(
        AuditLog(
            user_id=operator.id,
            action="dashboard.update_status",
            target=dashboard.report_key,
            detail=json.dumps({"from": previous, "to": status, "note": note}, ensure_ascii=False),
        )
    )
    await db.commit()
    return previous


async def replace_visibility(
    db: AsyncSession,
    dashboard: Dashboard,
    scope: str,
    targets: list[str],
    operator: User,
) -> None:
    """全量替换可见范围。

    all = 全员可见；restricted = 仅开发者和管理员；users = 在默认基础上追加指定用户/用户组
    （用户组在 targets 里写成 "group:<组id>"）。
    """
    user_ids: list[int] = []
    group_ids: list[int] = []
    if scope == "users":
        seen_users: set[int] = set()
        seen_groups: set[int] = set()
        for target in targets:
            if target.startswith(GROUP_TARGET_PREFIX):
                raw_group = target[len(GROUP_TARGET_PREFIX) :]
                try:
                    group_id = int(raw_group)
                except ValueError:
                    raise DashboardConfigError(f"无效的用户组标识: {target}") from None
                if group_id not in seen_groups:
                    seen_groups.add(group_id)
                    group_ids.append(group_id)
                continue
            try:
                user_id = int(target)
            except ValueError:
                raise DashboardConfigError(f"无效的用户标识: {target}") from None
            if user_id not in seen_users:
                seen_users.add(user_id)
                user_ids.append(user_id)
        if not user_ids and not group_ids:
            raise DashboardConfigError("指定用户或用户组时至少需要选择一个")
        if user_ids:
            active_ids = set(
                (
                    await db.scalars(
                        select(User.id).where(User.id.in_(user_ids), User.status == "active")
                    )
                ).all()
            )
            missing = [str(uid) for uid in user_ids if uid not in active_ids]
            if missing:
                raise DashboardConfigError(f"用户不存在或已停用: {', '.join(missing)}")
        if group_ids:
            existing_groups = set(
                (await db.scalars(select(UserGroup.id).where(UserGroup.id.in_(group_ids)))).all()
            )
            missing_groups = [str(gid) for gid in group_ids if gid not in existing_groups]
            if missing_groups:
                raise DashboardConfigError(f"用户组不存在: {', '.join(missing_groups)}")
    elif scope not in {"all", "restricted"}:
        raise DashboardConfigError("不再支持按角色/部门/姓名配置可见范围，请改用指定用户")

    await db.execute(
        delete(DashboardVisibility).where(DashboardVisibility.dashboard_id == dashboard.id)
    )
    if scope == "users":
        for user_id in user_ids:
            db.add(
                DashboardVisibility(
                    dashboard_id=dashboard.id, subject_type="user", subject_value=str(user_id)
                )
            )
        for group_id in group_ids:
            db.add(
                DashboardVisibility(
                    dashboard_id=dashboard.id, subject_type="group", subject_value=str(group_id)
                )
            )
    dashboard.visibility_scope = "all" if scope == "all" else "restricted"
    db.add(
        AuditLog(
            user_id=operator.id,
            action="dashboard.update_visibility",
            target=dashboard.report_key,
            detail=json.dumps({"scope": scope, "targets": targets}, ensure_ascii=False),
        )
    )
    await db.commit()


async def visibility_payload(db: AsyncSession, dashboard: Dashboard) -> dict:
    if dashboard.visibility_scope == "all":
        return {"scope": "all", "targets": []}
    rows = (
        await db.scalars(
            select(DashboardVisibility).where(DashboardVisibility.dashboard_id == dashboard.id)
        )
    ).all()
    if not rows:
        return {"scope": "restricted", "targets": []}
    if all(row.subject_type in {"user", "group"} for row in rows):
        targets = sorted(
            f"{GROUP_TARGET_PREFIX}{row.subject_value}"
            if row.subject_type == "group"
            else row.subject_value
            for row in rows
        )
        return {"scope": "users", "targets": targets}
    mapping = {
        "user": "users",
        "role": "roles",
        "department": "departments",
        "employee_id": "employee_ids",
        "name": "names",
    }
    scope = mapping.get(rows[0].subject_type, "restricted")
    return {"scope": scope, "targets": sorted(r.subject_value for r in rows)}


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()
