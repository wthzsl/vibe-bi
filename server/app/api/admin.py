"""管理接口：用户列表、角色分配、用户属性维护、审计查询与统计（仅 admin）。"""

import csv
import io
import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import delete, func, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.config import get_settings
from app.core.db import get_db
from app.core.identity.registry import build_sso_providers
from app.core.identity.wecom import WeComError
from app.core.passwords import hash_password
from app.core.roles import ROLE_PRIORITY
from app.models import (
    AuditLog,
    Dashboard,
    DashboardVersion,
    DataAsset,
    Department,
    QueryLog,
    ReportEvent,
    Role,
    Share,
    User,
    UserAttribute,
    UserGroupMember,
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
from app.services import connections, data_assets, identity_provisioning
from app.services.gateway import QueryExecutor, get_gateway

router = APIRouter(prefix="/api/admin", tags=["admin"])

admin_only = require_roles("admin")


class AuditItem(BaseModel):
    id: int
    user_id: int | None = None
    action: str
    target: str | None = None
    detail: str | None = None
    created_at: str | None = None


class AuditPage(BaseModel):
    items: list[AuditItem]
    total: int


class AuditCategoryCount(BaseModel):
    category: str
    count: int


class AuditActionCount(BaseModel):
    action: str
    count: int


class AuditUserCount(BaseModel):
    user_id: int | None = None
    name: str
    count: int


class AuditDayCount(BaseModel):
    date: str
    count: int


class AuditKpiValue(BaseModel):
    value: int
    previous: int | None = None


class AuditRatioKpiValue(BaseModel):
    value: float
    previous: float | None = None


class AuditKpis(BaseModel):
    active_reports: AuditKpiValue
    report_opens: AuditKpiValue
    report_queries: AuditKpiValue
    active_users: AuditKpiValue
    login_failures: AuditKpiValue
    online_users: AuditKpiValue
    daily_avg_visits: AuditRatioKpiValue


class AuditReportCount(BaseModel):
    report_key: str
    name: str
    count: int


class AuditUsageDay(BaseModel):
    date: str
    opens: int
    dev: int


class AuditStats(BaseModel):
    total: int
    by_category: list[AuditCategoryCount]
    top_actions: list[AuditActionCount]
    top_dev_actions: list[AuditActionCount]
    top_reports: list[AuditReportCount]
    by_user: list[AuditUserCount]
    by_day: list[AuditDayCount]
    usage_by_day: list[AuditUsageDay]
    kpis: AuditKpis


class UsageKpis(BaseModel):
    active_reports: AuditKpiValue
    report_opens: AuditKpiValue
    open_users: AuditKpiValue
    report_queries: AuditKpiValue


class UsageDay(BaseModel):
    date: str
    opens: int
    queries: int


class UsageReportRow(BaseModel):
    report_key: str
    name: str
    opens: int
    users: int
    queries: int


class UsageOverview(BaseModel):
    kpis: UsageKpis
    by_day: list[UsageDay]
    reports: list[UsageReportRow]


class UsageEventItem(BaseModel):
    id: int
    report_key: str
    report_name: str
    user_id: int | None = None
    source: str
    created_at: str | None = None


class UsageEventPage(BaseModel):
    items: list[UsageEventItem]
    total: int


# 审计类别 → action 前缀，用于界面上的大类筛选与统计
AUDIT_CATEGORIES: dict[str, tuple[str, ...]] = {
    "report": ("dashboard.", "asset."),
    "account": ("user.", "department.", "group."),
    "login": ("login",),
    "token": ("token.",),
    "dev": ("workspace.", "dev."),
}
AUDIT_ALL_PREFIXES: tuple[str, ...] = tuple(
    prefix for prefixes in AUDIT_CATEGORIES.values() for prefix in prefixes
)


class DepartmentItem(BaseModel):
    code: str
    name: str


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
    # 建号即写入数据范围：缺省 ALL（当前未启用数据权限，缺省即全部）；
    # 工号既是登录名也是属性，行级过滤/可见范围都按它匹配
    scope = (payload.data_scope or "").strip() or "ALL"
    # 部门名称能映射到代码时优先用部门代码，与后续在属性里改部门保持一致
    if payload.department:
        dept = await db.scalar(
            select(Department).where(Department.name == payload.department.strip())
        )
        if dept is not None:
            scope = dept.code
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


class ImportWecomRequest(BaseModel):
    dry_run: bool = False


class ImportWecomResult(BaseModel):
    members: int
    created: int
    skipped: int
    dry_run: bool


@router.post("/users/import-wecom", response_model=ImportWecomResult)
async def import_wecom_users(
    payload: ImportWecomRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> ImportWecomResult:
    """从企微通讯录导入全员：已在平台的（已绑定或工号匹配）跳过，新号统一为业务用户。"""
    settings = get_settings()
    provider = build_sso_providers(settings).get("wecom")
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="企微登录方式未启用")
    try:
        identities = await provider.list_members()
    except WeComError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    summary = await identity_provisioning.import_identities(
        db, identities, settings, dry_run=payload.dry_run
    )
    if not payload.dry_run:
        db.add(
            AuditLog(
                user_id=operator.id,
                action="user.import_wecom",
                target="wecom",
                detail=f"created={summary.created} skipped={summary.skipped}",
            )
        )
        await db.commit()
    return ImportWecomResult(
        members=summary.members,
        created=summary.created,
        skipped=summary.skipped,
        dry_run=payload.dry_run,
    )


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
    # 部门名称映射部门代码：写进 org_code 供行级过滤；部门表为空时跳过映射
    dept_code: str | None = None
    if changed.get("department"):
        name = changed["department"].strip()
        dept = await db.scalar(select(Department).where(Department.name == name))
        if dept is not None:
            dept_code = dept.code
        elif await db.scalar(select(Department.id).limit(1)) is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"部门不存在：{name}，请先同步部门数据",
            )

    for field, value in changed.items():
        if field == "department" and not value:
            value = None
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

    if dept_code is not None:
        attr = await db.scalar(
            select(UserAttribute).where(
                UserAttribute.user_id == user_id, UserAttribute.attr_key == "org_code"
            )
        )
        if attr is not None:
            attr.attr_value = dept_code
        else:
            db.add(UserAttribute(user_id=user_id, attr_key="org_code", attr_value=dept_code))
        changed["org_code"] = dept_code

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
    await db.execute(delete(UserGroupMember).where(UserGroupMember.user_id == user_id))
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


@router.get("/departments", response_model=list[DepartmentItem])
async def list_departments(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> list[DepartmentItem]:
    """部门字典：代码与名称的映射，供用户属性表单选择。"""
    rows = (await db.scalars(select(Department).order_by(Department.code))).all()
    return [DepartmentItem(code=row.code, name=row.name) for row in rows]


@router.post("/departments/sync", response_model=dict)
async def sync_departments(
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
    operator: User = Depends(admin_only),
) -> dict:
    """从 Doris 组织维表同步部门代码/名称：按 code 更新，不删除库内已有部门。"""
    sql = get_settings().departments_sync_sql.strip()
    if not sql:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="未配置部门同步 SQL（DEPARTMENTS_SYNC_SQL），请先在服务端 .env 配置",
        )
    columns, rows = await gateway.execute(sql, ())
    missing = {"code", "name"} - set(columns)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"同步 SQL 缺少列：{', '.join(sorted(missing))}（结果需含 code、name）",
        )

    existing = {row.code: row for row in (await db.scalars(select(Department))).all()}
    synced = 0
    for row in rows:
        code = str(row.get("code") or "").strip()
        name = str(row.get("name") or "").strip()
        if not code or not name:
            continue
        dept = existing.get(code)
        if dept is None:
            dept = Department(code=code, name=name)
            db.add(dept)
            existing[code] = dept
        else:
            dept.name = name
        synced += 1
    db.add(
        AuditLog(
            user_id=operator.id,
            action="department.sync",
            target="departments",
            detail=f"rows={synced}",
        )
    )
    await db.commit()
    return {"synced": synced}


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


def _parse_audit_time(value: str | None) -> datetime | None:
    """解析 ISO 时间（含日期）；带时区一律换算成 UTC 去时区存储口径。"""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="时间格式不正确，应为 ISO 时间"
        ) from None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _audit_conditions(
    category: str | None,
    action: str | None,
    user_id: int | None,
    target: str | None,
    q: str | None,
    start: str | None,
    end: str | None,
) -> list:
    """把审计查询条件拼成 SQL 条件列表，查询与统计共用同一套筛选口径。"""
    conditions = []
    if category:
        if category == "other":
            conditions.append(
                not_(or_(*[AuditLog.action.like(f"{prefix}%") for prefix in AUDIT_ALL_PREFIXES]))
            )
        else:
            prefixes = AUDIT_CATEGORIES.get(category)
            if prefixes is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=f"未知的审计类别: {category}"
                )
            conditions.append(or_(*[AuditLog.action.like(f"{prefix}%") for prefix in prefixes]))
    if action:
        conditions.append(AuditLog.action.like(f"{action}%"))
    if user_id is not None:
        conditions.append(AuditLog.user_id == user_id)
    if target:
        conditions.append(AuditLog.target == target)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        conditions.append(
            or_(
                AuditLog.action.like(like, escape="\\"),
                AuditLog.target.like(like, escape="\\"),
                AuditLog.detail.like(like, escape="\\"),
            )
        )
    start_at = _parse_audit_time(start)
    if start_at is not None:
        conditions.append(AuditLog.created_at >= start_at)
    end_at = _parse_audit_time(end)
    if end_at is not None:
        conditions.append(AuditLog.created_at < end_at)
    return conditions


def _audit_item(row: AuditLog) -> AuditItem:
    return AuditItem(
        id=row.id,
        user_id=row.user_id,
        action=row.action,
        target=row.target,
        detail=row.detail,
        created_at=row.created_at.isoformat() if row.created_at else None,
    )


@router.get("/audit", response_model=AuditPage)
async def list_audit(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    category: str | None = Query(default=None, max_length=32),
    action: str | None = Query(default=None, max_length=64),
    user_id: int | None = Query(default=None),
    target: str | None = Query(default=None, max_length=255),
    q: str | None = Query(default=None, max_length=128),
    start: str | None = Query(default=None, max_length=40),
    end: str | None = Query(default=None, max_length=40),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> AuditPage:
    """审计流水按需查询：类别/动作前缀/操作人/对象/关键字/时间（[start, end)），按 id 倒序分页。"""
    conditions = _audit_conditions(category, action, user_id, target, q, start, end)
    total = await db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0
    rows = (
        await db.scalars(
            select(AuditLog)
            .where(*conditions)
            .order_by(AuditLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return AuditPage(items=[_audit_item(row) for row in rows], total=total)


def _window_conditions(column, start_at: datetime | None, end_at: datetime | None) -> list:
    conditions = []
    if start_at is not None:
        conditions.append(column >= start_at)
    if end_at is not None:
        conditions.append(column < end_at)
    return conditions


def _is_dev_action(action: str) -> bool:
    return action.startswith(AUDIT_CATEGORIES["dev"])


async def _usage_metrics(
    db: AsyncSession,
    start_at: datetime | None,
    end_at: datetime | None,
    user_id: int | None,
) -> dict[str, int]:
    """平台使用指标：访问/查询来自使用记录，登录失败来自审计；只受时间与操作人约束。"""
    open_conds = _window_conditions(ReportEvent.created_at, start_at, end_at)
    audit_conds = _window_conditions(AuditLog.created_at, start_at, end_at)
    query_conds = _window_conditions(QueryLog.created_at, start_at, end_at)
    if user_id is not None:
        open_conds.append(ReportEvent.user_id == user_id)
        audit_conds.append(AuditLog.user_id == user_id)
        query_conds.append(QueryLog.user_id == user_id)

    report_opens = (
        await db.scalar(select(func.count()).select_from(ReportEvent).where(*open_conds)) or 0
    )
    active_reports = (
        await db.scalar(
            select(func.count(func.distinct(ReportEvent.report_key))).where(*open_conds)
        )
        or 0
    )
    report_queries = (
        await db.scalar(select(func.count()).select_from(QueryLog).where(*query_conds)) or 0
    )
    open_users = set((await db.scalars(select(ReportEvent.user_id).where(*open_conds))).all())
    query_users = set((await db.scalars(select(QueryLog.user_id).where(*query_conds))).all())
    audit_users = set((await db.scalars(select(AuditLog.user_id).where(*audit_conds))).all())
    active_users = len((open_users | query_users | audit_users) - {None})
    login_failures = (
        await db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(*audit_conds, AuditLog.action == "login.failed")
        )
        or 0
    )
    return {
        "active_reports": active_reports,
        "report_opens": report_opens,
        "report_queries": report_queries,
        "active_users": active_users,
        "login_failures": login_failures,
    }


@router.get("/audit/stats", response_model=AuditStats)
async def audit_stats(
    category: str | None = Query(default=None, max_length=32),
    action: str | None = Query(default=None, max_length=64),
    user_id: int | None = Query(default=None),
    target: str | None = Query(default=None, max_length=255),
    q: str | None = Query(default=None, max_length=128),
    start: str | None = Query(default=None, max_length=40),
    end: str | None = Query(default=None, max_length=40),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> AuditStats:
    """审计统计：总数/按天用完整筛选；类别/动作/操作人榜忽略自身维度筛选，便于点击切换条件。

    KPI 与使用趋势只受时间范围（与上一等长周期的环比）及操作人约束，不受类别/关键词影响。
    """
    start_at = _parse_audit_time(start)
    end_at = _parse_audit_time(end)
    conditions = _audit_conditions(category, action, user_id, target, q, start, end)
    total = await db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0

    # 类别分布：忽略 category 自身，点选某个类别后其余类别仍可见
    category_conditions = _audit_conditions(None, action, user_id, target, q, start, end)
    action_rows = (
        await db.execute(
            select(AuditLog.action, func.count())
            .where(*category_conditions)
            .group_by(AuditLog.action)
        )
    ).all()
    category_totals: dict[str, int] = {}
    for action_code, count in action_rows:
        matched = next(
            (
                name
                for name, prefixes in AUDIT_CATEGORIES.items()
                if action_code.startswith(prefixes)
            ),
            "other",
        )
        category_totals[matched] = category_totals.get(matched, 0) + count

    # 动作榜：忽略 action 自身，开发调试动作单列
    action_scope = _audit_conditions(category, None, user_id, target, q, start, end)
    action_rows = (
        await db.execute(
            select(AuditLog.action, func.count()).where(*action_scope).group_by(AuditLog.action)
        )
    ).all()
    action_counts = sorted(action_rows, key=lambda row: row[1], reverse=True)
    biz_actions = [(code, count) for code, count in action_counts if not _is_dev_action(code)]
    dev_actions = [(code, count) for code, count in action_counts if _is_dev_action(code)]

    # 操作人榜：忽略 user_id 自身，点选某个操作人后其余人仍可见
    user_scope = _audit_conditions(category, action, None, target, q, start, end)
    user_rows = (
        await db.execute(
            select(AuditLog.user_id, func.count())
            .where(*user_scope)
            .group_by(AuditLog.user_id)
            .order_by(func.count().desc())
            .limit(10)
        )
    ).all()
    user_ids = [uid for uid, _ in user_rows if uid is not None]
    names = (
        dict((await db.execute(select(User.id, User.name).where(User.id.in_(user_ids)))).all())
        if user_ids
        else {}
    )

    day_expr = func.date(AuditLog.created_at)
    day_rows = (
        await db.execute(
            select(day_expr, func.count()).where(*conditions).group_by(day_expr).order_by(day_expr)
        )
    ).all()

    now = datetime.now(UTC).replace(tzinfo=None)
    window_end = end_at if end_at is not None else now
    prev_start: datetime | None = None
    if start_at is not None and window_end > start_at:
        prev_start = start_at - (window_end - start_at)
    current_metrics = await _usage_metrics(db, start_at, window_end, user_id)
    previous_metrics = (
        await _usage_metrics(db, prev_start, start_at, user_id) if prev_start is not None else None
    )
    online_since = now - timedelta(minutes=15)
    online_ids: set[int] = set()
    for model in (ReportEvent, QueryLog, AuditLog):
        online_conditions = [model.created_at >= online_since, model.user_id.is_not(None)]
        if user_id is not None:
            online_conditions.append(model.user_id == user_id)
        online_ids.update((await db.scalars(select(model.user_id).where(*online_conditions))).all())
    online_users = len(online_ids)

    # 趋势双系列：报表访问（业务看数）vs 开发调试（研发刷接口）
    open_conds = _window_conditions(ReportEvent.created_at, start_at, window_end)
    dev_conds = _window_conditions(AuditLog.created_at, start_at, window_end)
    if user_id is not None:
        open_conds.append(ReportEvent.user_id == user_id)
        dev_conds.append(AuditLog.user_id == user_id)
    dev_conds.append(
        or_(*[AuditLog.action.like(f"{prefix}%") for prefix in AUDIT_CATEGORIES["dev"]])
    )
    open_day_expr = func.date(ReportEvent.created_at)
    open_day_rows = (
        await db.execute(
            select(open_day_expr, func.count()).where(*open_conds).group_by(open_day_expr)
        )
    ).all()
    dev_day_rows = (
        await db.execute(select(day_expr, func.count()).where(*dev_conds).group_by(day_expr))
    ).all()
    usage_days: dict[str, list[int]] = {}
    for day, count in open_day_rows:
        if day is not None:
            usage_days.setdefault(str(day), [0, 0])[0] = count
    for day, count in dev_day_rows:
        if day is not None:
            usage_days.setdefault(str(day), [0, 0])[1] = count
    usage_by_day = [
        AuditUsageDay(date=day, opens=counts[0], dev=counts[1])
        for day, counts in sorted(usage_days.items())
    ]

    if start_at is not None and window_end > start_at:
        current_days = max(1.0, (window_end - start_at).total_seconds() / 86400)
    else:
        current_days = max(1.0, float(len(usage_days)))
    current_avg_visits = round(current_metrics["report_opens"] / current_days, 1)
    previous_avg_visits: float | None = None
    if previous_metrics is not None and prev_start is not None and start_at is not None:
        previous_days = max(1.0, (start_at - prev_start).total_seconds() / 86400)
        previous_avg_visits = round(previous_metrics["report_opens"] / previous_days, 1)
    kpis = AuditKpis(
        **{
            key: AuditKpiValue(
                value=value,
                previous=None if previous_metrics is None else previous_metrics[key],
            )
            for key, value in current_metrics.items()
        },
        online_users=AuditKpiValue(value=online_users, previous=None),
        daily_avg_visits=AuditRatioKpiValue(value=current_avg_visits, previous=previous_avg_visits),
    )

    report_rows = (
        await db.execute(
            select(ReportEvent.report_key, func.count())
            .where(*open_conds)
            .group_by(ReportEvent.report_key)
            .order_by(func.count().desc())
            .limit(5)
        )
    ).all()
    report_keys = [key for key, _ in report_rows]
    report_names = (
        dict(
            (
                await db.execute(
                    select(Dashboard.report_key, Dashboard.name).where(
                        Dashboard.report_key.in_(report_keys)
                    )
                )
            ).all()
        )
        if report_keys
        else {}
    )

    return AuditStats(
        total=total,
        by_category=[
            AuditCategoryCount(category=name, count=count)
            for name, count in sorted(
                category_totals.items(), key=lambda item: item[1], reverse=True
            )
        ],
        top_actions=[
            AuditActionCount(action=action_code, count=count)
            for action_code, count in biz_actions[:8]
        ],
        top_dev_actions=[
            AuditActionCount(action=action_code, count=count)
            for action_code, count in dev_actions[:5]
        ],
        top_reports=[
            AuditReportCount(report_key=key, name=report_names.get(key, key), count=count)
            for key, count in report_rows
        ],
        by_user=[
            AuditUserCount(
                user_id=uid,
                name="系统" if uid is None else names.get(uid, "已删除账号"),
                count=count,
            )
            for uid, count in user_rows
        ],
        by_day=[
            AuditDayCount(date=str(day), count=count) for day, count in day_rows if day is not None
        ],
        usage_by_day=usage_by_day,
        kpis=kpis,
    )


def _usage_conditions(
    time_column,
    report_column,
    start_at: datetime | None,
    end_at: datetime | None,
    report_key: str | None,
) -> list:
    conditions = _window_conditions(time_column, start_at, end_at)
    if report_key:
        conditions.append(report_column == report_key)
    return conditions


async def _report_usage_metrics(
    db: AsyncSession,
    start_at: datetime | None,
    end_at: datetime | None,
    report_key: str | None,
) -> dict[str, int]:
    open_conds = _usage_conditions(
        ReportEvent.created_at, ReportEvent.report_key, start_at, end_at, report_key
    )
    query_conds = _usage_conditions(
        QueryLog.created_at, QueryLog.report_id, start_at, end_at, report_key
    )
    return {
        "active_reports": await db.scalar(
            select(func.count(func.distinct(ReportEvent.report_key))).where(*open_conds)
        )
        or 0,
        "report_opens": await db.scalar(
            select(func.count()).select_from(ReportEvent).where(*open_conds)
        )
        or 0,
        "open_users": await db.scalar(
            select(func.count(func.distinct(ReportEvent.user_id))).where(*open_conds)
        )
        or 0,
        "report_queries": await db.scalar(
            select(func.count()).select_from(QueryLog).where(*query_conds)
        )
        or 0,
    }


async def _report_usage_days(
    db: AsyncSession,
    start_at: datetime | None,
    end_at: datetime | None,
    report_key: str | None,
) -> list[UsageDay]:
    open_conds = _usage_conditions(
        ReportEvent.created_at, ReportEvent.report_key, start_at, end_at, report_key
    )
    query_conds = _usage_conditions(
        QueryLog.created_at, QueryLog.report_id, start_at, end_at, report_key
    )
    open_day = func.date(ReportEvent.created_at)
    query_day = func.date(QueryLog.created_at)
    days: dict[str, list[int]] = {}
    open_rows = (
        await db.execute(select(open_day, func.count()).where(*open_conds).group_by(open_day))
    ).all()
    for day, count in open_rows:
        if day is not None:
            days.setdefault(str(day), [0, 0])[0] = count
    query_rows = (
        await db.execute(select(query_day, func.count()).where(*query_conds).group_by(query_day))
    ).all()
    for day, count in query_rows:
        if day is not None:
            days.setdefault(str(day), [0, 0])[1] = count
    return [
        UsageDay(date=day, opens=counts[0], queries=counts[1])
        for day, counts in sorted(days.items())
    ]


async def _usage_report_ranking(
    db: AsyncSession, start_at: datetime | None, end_at: datetime | None
) -> list[UsageReportRow]:
    open_conds = _window_conditions(ReportEvent.created_at, start_at, end_at)
    query_conds = _window_conditions(QueryLog.created_at, start_at, end_at)
    open_rows = (
        await db.execute(
            select(
                ReportEvent.report_key,
                func.count(),
                func.count(func.distinct(ReportEvent.user_id)),
            )
            .where(*open_conds)
            .group_by(ReportEvent.report_key)
        )
    ).all()
    query_rows = (
        await db.execute(
            select(QueryLog.report_id, func.count())
            .where(*query_conds)
            .group_by(QueryLog.report_id)
        )
    ).all()
    merged: dict[str, list[int]] = {}
    for key, opens, users in open_rows:
        if key:
            merged.setdefault(key, [0, 0, 0])[:2] = [opens, users]
    for key, queries in query_rows:
        if key:
            merged.setdefault(key, [0, 0, 0])[2] = queries
    keys = sorted(merged, key=lambda key: (-merged[key][0], -merged[key][2], key))[:50]
    names = (
        dict(
            (
                await db.execute(
                    select(Dashboard.report_key, Dashboard.name).where(
                        Dashboard.report_key.in_(keys)
                    )
                )
            ).all()
        )
        if keys
        else {}
    )
    return [
        UsageReportRow(
            report_key=key,
            name=names.get(key, key),
            opens=merged[key][0],
            users=merged[key][1],
            queries=merged[key][2],
        )
        for key in keys
    ]


@router.get("/usage/overview", response_model=UsageOverview)
async def usage_overview(
    report_key: str | None = Query(default=None, max_length=128),
    start: str | None = Query(default=None, max_length=40),
    end: str | None = Query(default=None, max_length=40),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> UsageOverview:
    """报表使用概览：KPI/趋势可限定单报表，排行始终展示全部报表便于切换。"""
    start_at = _parse_audit_time(start)
    end_at = _parse_audit_time(end)
    now = datetime.now(UTC).replace(tzinfo=None)
    window_end = end_at if end_at is not None else now
    prev_start: datetime | None = None
    if start_at is not None and window_end > start_at:
        prev_start = start_at - (window_end - start_at)
    current = await _report_usage_metrics(db, start_at, window_end, report_key)
    previous = (
        await _report_usage_metrics(db, prev_start, start_at, report_key)
        if prev_start is not None
        else None
    )
    return UsageOverview(
        kpis=UsageKpis(
            **{
                key: AuditKpiValue(
                    value=value,
                    previous=None if previous is None else previous[key],
                )
                for key, value in current.items()
            }
        ),
        by_day=await _report_usage_days(db, start_at, window_end, report_key),
        reports=await _usage_report_ranking(db, start_at, window_end),
    )


@router.get("/usage/events", response_model=UsageEventPage)
async def usage_events(
    report_key: str | None = Query(default=None, max_length=128),
    start: str | None = Query(default=None, max_length=40),
    end: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> UsageEventPage:
    """报表访问明细：仅来自 ReportEvent（门户打开 / 分享链接），不含保存、生成、撤销等操作。"""
    start_at = _parse_audit_time(start)
    end_at = _parse_audit_time(end)
    now = datetime.now(UTC).replace(tzinfo=None)
    conditions = _usage_conditions(
        ReportEvent.created_at,
        ReportEvent.report_key,
        start_at,
        end_at if end_at is not None else now,
        report_key,
    )
    total = await db.scalar(select(func.count()).select_from(ReportEvent).where(*conditions)) or 0
    rows = (
        await db.scalars(
            select(ReportEvent)
            .where(*conditions)
            .order_by(ReportEvent.created_at.desc(), ReportEvent.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    keys = {row.report_key for row in rows if row.report_key}
    names = (
        dict(
            (
                await db.execute(
                    select(Dashboard.report_key, Dashboard.name).where(
                        Dashboard.report_key.in_(keys)
                    )
                )
            ).all()
        )
        if keys
        else {}
    )
    return UsageEventPage(
        items=[
            UsageEventItem(
                id=row.id,
                report_key=row.report_key,
                report_name=names.get(row.report_key, row.report_key),
                user_id=row.user_id,
                source=row.source,
                created_at=row.created_at.isoformat() if row.created_at else None,
            )
            for row in rows
        ],
        total=total,
    )


@router.get("/audit/export")
async def export_audit_csv(
    category: str | None = Query(default=None, max_length=32),
    action: str | None = Query(default=None, max_length=64),
    user_id: int | None = Query(default=None),
    target: str | None = Query(default=None, max_length=255),
    q: str | None = Query(default=None, max_length=128),
    start: str | None = Query(default=None, max_length=40),
    end: str | None = Query(default=None, max_length=40),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> Response:
    """按当前筛选条件导出全部审计记录为 CSV（不分页，UTF-8 BOM 便于 Excel 直接打开）。"""
    conditions = _audit_conditions(category, action, user_id, target, q, start, end)
    rows = (
        await db.scalars(select(AuditLog).where(*conditions).order_by(AuditLog.id.desc()))
    ).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["时间", "操作人ID", "动作", "对象", "详情"])
    for row in rows:
        writer.writerow(
            [
                row.created_at.isoformat() if row.created_at else "",
                "" if row.user_id is None else row.user_id,
                row.action,
                row.target or "",
                row.detail or "",
            ]
        )
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit_logs.csv"'},
    )


@router.put("/users/{user_id}/attributes", response_model=dict)
async def update_attributes(
    user_id: int,
    payload: UpdateAttributesRequest,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """全量替换用户属性：行级权限注入的依据。"""
    await _get_user_or_404(db, user_id)

    if data_assets.DATA_DOMAINS_ATTR in payload.attributes:
        payload.attributes[data_assets.DATA_DOMAINS_ATTR] = data_assets.normalize_user_tags(
            payload.attributes[data_assets.DATA_DOMAINS_ATTR]
        )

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


class AssetTableRef(BaseModel):
    connection: str = "doris"
    database: str
    table: str


class AssetTagsUpdate(BaseModel):
    tables: list[AssetTableRef]
    tags: list[str] = []


def _asset_item(asset: DataAsset) -> dict:
    return {
        "id": asset.id,
        "datasource": asset.datasource,
        "database": asset.database_name,
        "table": asset.table_name,
        "comment": asset.comment or "",
        "tags": data_assets.parse_tags(asset.tags),
        "active": asset.active,
        "synced_at": asset.synced_at.isoformat() if asset.synced_at else None,
    }


@router.get("/asset-tags", response_model=list[str])
async def list_asset_tags(
    db: AsyncSession = Depends(get_db), _: User = Depends(admin_only)
) -> list[str]:
    """数据资产里已使用的标签（有效资产去重排序），供打标签与数据权限表单选择。"""
    assets = (await db.scalars(select(DataAsset).where(DataAsset.active.is_(True)))).all()
    tags: set[str] = set()
    for asset in assets:
        tags.update(data_assets.parse_tags(asset.tags))
    return sorted(tags)


@router.get("/data-assets")
async def list_data_assets(
    keyword: str | None = Query(default=None, max_length=128),
    connection: str | None = Query(default=None, max_length=32, description="只看某个数据连接"),
    include_inactive: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> dict:
    """数据资产清单：按连接与关键字筛选。"""
    stmt = select(DataAsset).order_by(DataAsset.database_name, DataAsset.table_name)
    if connection:
        stmt = stmt.where(DataAsset.datasource == connection)
    assets = (await db.scalars(stmt)).all()
    kw = (keyword or "").strip().lower()
    items: list[dict] = []
    for asset in assets:
        if not include_inactive and not asset.active:
            continue
        if kw and not any(
            kw in text.lower()
            for text in (asset.database_name, asset.table_name, asset.comment or "")
        ):
            continue
        items.append(_asset_item(asset))
    return {"items": items, "total": len(items)}


@router.post("/data-assets/sync")
async def sync_data_assets(
    connection: str | None = Query(
        default=None, max_length=32, description="数据连接名，不传走默认"
    ),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
    operator: User = Depends(admin_only),
) -> dict:
    """从指定数据连接同步表清单：只增改表信息，不动已有标签；消失的表标失效。"""
    try:
        config = await connections.resolve(db, connection)
    except connections.ConnectionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    try:
        result = await data_assets.sync_assets(db, gateway, config)
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="元数据查询超时"
        ) from None
    except Exception as exc:  # noqa: BLE001 - 数据库错误统一转 502
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"同步表清单失败：{exc}"
        ) from None
    db.add(
        AuditLog(
            user_id=operator.id,
            action="data_asset.sync",
            target=config.name,
            detail=json.dumps(result, ensure_ascii=False),
        )
    )
    await db.commit()
    return result


@router.put("/data-assets/tags")
async def update_asset_tags(
    payload: AssetTagsUpdate,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """批量设置数据资产标签：自由标签列表，空数组清除标签。"""
    tags = data_assets.normalize_tags(payload.tags)
    if not payload.tables:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请先选择数据表")

    mapped: list[DataAsset] = []
    for ref in payload.tables:
        asset = await db.scalar(
            select(DataAsset).where(
                DataAsset.datasource == ref.connection,
                func.lower(DataAsset.database_name) == ref.database.strip().lower(),
                func.lower(DataAsset.table_name) == ref.table.strip().lower(),
            )
        )
        if asset is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"数据资产不存在：{ref.database}.{ref.table}",
            )
        mapped.append(asset)

    serialized = json.dumps(tags, ensure_ascii=False)
    for asset in mapped:
        asset.tags = serialized
    db.add(
        AuditLog(
            user_id=operator.id,
            action="data_asset.update_tags",
            target=f"{len(mapped)} tables",
            detail=json.dumps(
                {
                    "tags": tags,
                    "tables": [f"{a.database_name}.{a.table_name}" for a in mapped][:20],
                },
                ensure_ascii=False,
            ),
        )
    )
    await db.commit()
    return {"updated": len(mapped), "tags": tags}
