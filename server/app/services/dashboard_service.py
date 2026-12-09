"""报表资产的领域逻辑：配置校验、可见范围判定、版本快照与发布。"""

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
)
from app.schemas.dashboard import DashboardConfig
from app.services.user_attrs import load_user_attributes
from app.services.validator import QueryValidationError, validate_sql_template


class DashboardPermissionError(PermissionError):
    """无权限访问该报表，对外 403。"""


class DashboardConfigError(ValueError):
    """配置不合法，对外 400。"""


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


async def can_view(
    db: AsyncSession, dashboard: Dashboard, user: User, role_codes: set[str]
) -> bool:
    """可见性判定：管理员全通；作者全通；其他人看已上线（active + 指针非空）+ 授权明细。

    已下线（offline）的报表只对 developer 角色可见（便于排障与捞回），业务用户完全隐身。
    """
    if "admin" in role_codes or dashboard.owner_id == user.id:
        return True
    # 已归档 = 软删除，对其他人彻底隐身；作者与管理员仍能访问以便恢复
    if dashboard.status == "archived":
        return False
    # 已下线：保留上次上线的版本供开发者预览，业务用户不可见
    if dashboard.status == "offline":
        return "developer" in role_codes
    # active 但指针为空 = 未发布的隐式草稿态，同样对外隐身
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
    for row in rows.all():
        if row.subject_type == "role" and row.subject_value in role_codes:
            return True
        if row.subject_type in {
            "department",
            "employee_id",
            "name",
        } and row.subject_value == attrs.get(row.subject_type):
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
    """追加一条配置快照（可携带 HTML 资产），版本号单调递增。"""
    max_version = await db.scalar(
        select(func.max(DashboardVersion.version)).where(
            DashboardVersion.dashboard_id == dashboard.id
        )
    )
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
    return version


async def prune_versions(db: AsyncSession, dashboard: Dashboard) -> list[int]:
    """版本裁剪：单条报表只留最近 N 个快照（含线上版本），更早的物理删除。

    线上版本始终占一个名额：即使它不是最新的（显式发布旧版本），也只从候选历史里挤掉一个，
    避免把正在对外服务的版本删掉。N <= 0 表示不裁剪。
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
    # 候选历史按版本号从新到旧；线上版本必留，因此历史只留 keep-1 个名额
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


async def publish_version(
    db: AsyncSession,
    dashboard: Dashboard,
    version: DashboardVersion,
    operator: User,
    action: str = "dashboard.publish",
) -> None:
    """发布：只移动指针 + 确保状态为 active，不复制数据，并按留存数裁剪更早的快照。"""
    dashboard.current_version_id = version.id
    dashboard.status = "active"
    dashboard.name = json.loads(version.config_json).get("name") or dashboard.name
    db.add(
        AuditLog(
            user_id=operator.id,
            action=action,
            target=dashboard.report_key,
            detail=f"version={version.version}",
        )
    )
    await prune_versions(db, dashboard)
    await db.commit()


async def set_status(
    db: AsyncSession,
    dashboard: Dashboard,
    status: str,
    operator: User,
    note: str | None = None,
) -> str:
    """改状态（上线 / 下线 / 归档删除），返回变更前状态。

    上线与下线都必须已有发布版本（指针非空）：上线避免上架一个从未发布的报表，下线避免把
    从未上线的报表标成「已下线」而丢不出恢复线索；从未发布的报表请走 publish。
    """
    if status in {"active", "offline"} and dashboard.current_version_id is None:
        raise DashboardConfigError("报表尚无已发布版本，请先发布而不是直接改上线/下线状态")
    previous = dashboard.status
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
    """全量替换可见范围：all 清空明细，其余按 subject_type 落行。"""
    await db.execute(
        delete(DashboardVisibility).where(DashboardVisibility.dashboard_id == dashboard.id)
    )
    if scope != "all":
        subject_type = {
            "roles": "role",
            "departments": "department",
            "employee_ids": "employee_id",
            "names": "name",
            "users": "user",
        }[scope]
        for target in targets:
            db.add(
                DashboardVisibility(
                    dashboard_id=dashboard.id, subject_type=subject_type, subject_value=target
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
    rows = await db.scalars(
        select(DashboardVisibility).where(DashboardVisibility.dashboard_id == dashboard.id)
    )
    rows = rows.all()
    if not rows:
        return {"scope": "all", "targets": []}
    mapping = {
        "user": "users",
        "role": "roles",
        "department": "departments",
        "employee_id": "employee_ids",
        "name": "names",
    }
    scope = mapping[rows[0].subject_type]
    return {"scope": scope, "targets": sorted(r.subject_value for r in rows)}


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()
