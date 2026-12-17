"""数据资产与业务域权限：表资产标签、用户可访问域、SQL 表名解析与范围校验。

规则：
- 资产表里没有任何有效资产（还没同步过表清单）时跳过检查，保持接入前行为
- tags 为 JSON 数组，第 0 个元素是业务域 code，其余标签暂不参与权限
- 用户属性 data_domains 缺省 / 空 / ALL = 全部域：不做任何拦截，未登记 / 未打标签的表也可访问
- 仅当账号限定了具体业务域列表时才按域拦截，未登记 / 未打标签的表对其不可用
- 查看者不走域检查（由报表可见范围管），只约束开发者
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import sqlglot
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp

from app.core.config import get_settings
from app.models import DataAsset, User, UserAttribute
from app.services.validator import PARAM_PLACEHOLDER, ROW_FILTER_PLACEHOLDER, strip_comments

DATA_DOMAINS_ATTR = "data_domains"

BUSINESS_DOMAINS: list[dict[str, str]] = [
    {"code": "HR", "name": "人力资源"},
    {"code": "FIN", "name": "财务"},
    {"code": "SCM", "name": "供应链与采购、仓储"},
    {"code": "PMC", "name": "计划与物控"},
    {"code": "OPS", "name": "运营（项目交付、设施能源、流程建设）"},
    {"code": "QUA", "name": "质量"},
    {"code": "MFG", "name": "生产制造"},
    {"code": "OTHER", "name": "其他"},
]
DOMAIN_CODES = {item["code"] for item in BUSINESS_DOMAINS}
DOMAIN_NAMES = {item["code"]: item["name"] for item in BUSINESS_DOMAINS}

SYSTEM_SCHEMAS = ("information_schema", "mysql", "__internal_schema", "sys")
# 非业务库（dbt 测试结果、基准、演示、临时库）不进入数据资产清单
EXCLUDED_SCHEMAS = (
    *SYSTEM_SCHEMAS,
    "benchmark_db",
    "test_failures",
    "test_db",
    "demo",
    "mj_chat",
    "tmp",
)


class DataScopeError(ValueError):
    """查询超出当前账号的业务域授权范围，对外返回 403。"""


class TableParseError(ValueError):
    """SQL 无法解析，无法确认引用的表，对外返回 400。"""


def parse_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def normalize_tags(tags: list[str]) -> list[str]:
    """规范化标签列表：去空、去重保序；非空时第一个必须是已知业务域 code。"""
    result: list[str] = []
    for tag in tags:
        cleaned = str(tag).strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)
    if result and result[0] not in DOMAIN_CODES:
        raise ValueError(f"第一个标签必须是业务域：{', '.join(sorted(DOMAIN_CODES))}")
    return result


def normalize_user_domains(value: str | None) -> str:
    """校验并规范化用户数据权限属性值：空 / ALL = 全部业务域，否则是逗号分隔的业务域 code。"""
    raw = (value or "").strip()
    if raw == "" or raw.upper() == "ALL":
        return "ALL"
    codes = [part.strip() for part in raw.split(",") if part.strip()]
    unknown = [code for code in codes if code not in DOMAIN_CODES]
    if unknown:
        raise ValueError(f"未知业务域：{', '.join(unknown)}")
    deduped = list(dict.fromkeys(codes))
    return "ALL" if len(deduped) == len(DOMAIN_CODES) else ",".join(deduped)


def extract_tables(sql_template: str, default_database: str) -> list[tuple[str, str]]:
    """解析 SQL 引用的真实表，返回小写归一、去重后的 (库, 表) 列表。

    - 占位符先替换成可解析的字面量；CTE 名称不算真实表
    - 不带库前缀的表按默认库补齐
    """
    sql = strip_comments(sql_template)
    sql = ROW_FILTER_PLACEHOLDER.sub("1=1", sql)
    sql = PARAM_PLACEHOLDER.sub("'x'", sql)
    try:
        tree = sqlglot.parse_one(sql, read="doris")
    except Exception as exc:  # noqa: BLE001 - 解析器异常类型多，统一转业务错误
        raise TableParseError(f"SQL 无法解析，无法校验数据权限：{exc}") from exc
    if tree is None:
        raise TableParseError("SQL 无法解析，无法校验数据权限")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE) if cte.alias_or_name}
    tables: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for table in tree.find_all(exp.Table):
        name = (table.name or "").strip()
        if not name:
            continue
        database = (table.db or "").strip()
        if not database:
            if name.lower() in cte_names:
                continue
            database = default_database
        key = (database.lower(), name.lower())
        if key not in seen:
            seen.add(key)
            tables.append(key)
    return tables


async def assets_enabled(db: AsyncSession) -> bool:
    total = await db.scalar(
        select(func.count()).select_from(DataAsset).where(DataAsset.active.is_(True))
    )
    return bool(total)


async def get_user_domain_scope(
    db: AsyncSession, user: User, role_codes: set[str] | frozenset[str]
) -> set[str] | None:
    """当前账号可访问的业务域集合；None 表示不受限（管理员或全部域）。"""
    if "admin" in role_codes:
        return None
    value = await db.scalar(
        select(UserAttribute.attr_value).where(
            UserAttribute.user_id == user.id, UserAttribute.attr_key == DATA_DOMAINS_ATTR
        )
    )
    raw = (value or "").strip()
    if raw == "" or raw.upper() == "ALL":
        # 全部域：不做任何拦截校验
        return None
    return {part.strip() for part in raw.split(",") if part.strip() in DOMAIN_CODES}


async def fetch_assets(
    db: AsyncSession, tables: list[tuple[str, str]]
) -> dict[tuple[str, str], DataAsset]:
    """按小写 (库, 表) 批量取资产记录。"""
    if not tables:
        return {}
    databases = {db_name for db_name, _ in tables}
    names = {table_name for _, table_name in tables}
    rows = (
        await db.scalars(
            select(DataAsset).where(
                func.lower(DataAsset.database_name).in_(databases),
                func.lower(DataAsset.table_name).in_(names),
            )
        )
    ).all()
    mapping: dict[tuple[str, str], DataAsset] = {}
    for asset in rows:
        mapping[(asset.database_name.lower(), asset.table_name.lower())] = asset
    return mapping


def asset_domain(asset: DataAsset) -> str | None:
    tags = parse_tags(asset.tags)
    if not tags or tags[0] not in DOMAIN_CODES:
        return None
    return tags[0]


def can_use_asset(scope: set[str] | None, asset: DataAsset | None) -> bool:
    """scope=None（管理员 / 全部域）不限制；其余账号需要资产有效且业务域在授权范围内。"""
    if scope is None:
        return True
    if asset is None or not asset.active:
        return False
    domain = asset_domain(asset)
    return domain is not None and domain in scope


def _deny_reason(scope: set[str], db_name: str, table_name: str, asset: DataAsset | None) -> str:
    if asset is None or not asset.active:
        return f"表 {db_name}.{table_name} 未登记数据资产，仅管理员可访问"
    domain = asset_domain(asset)
    if domain is None:
        return f"表 {db_name}.{table_name} 未标记业务域，仅管理员可访问"
    name = DOMAIN_NAMES.get(domain, domain)
    return f"表 {db_name}.{table_name} 属于「{name}」域，当前账号无权限"


async def check_tables_allowed(
    db: AsyncSession,
    user: User,
    role_codes: set[str] | frozenset[str],
    tables: list[tuple[str, str]],
) -> None:
    """校验这些表都在当前账号可访问的业务域内，越权抛 DataScopeError。"""
    if not tables:
        return
    scope = await get_user_domain_scope(db, user, role_codes)
    if scope is None or not await assets_enabled(db):
        return
    assets = await fetch_assets(db, tables)
    for db_name, table_name in tables:
        asset = assets.get((db_name, table_name))
        if not can_use_asset(scope, asset):
            raise DataScopeError(_deny_reason(scope, db_name, table_name, asset))


async def check_sql_allowed(
    db: AsyncSession,
    user: User,
    role_codes: set[str] | frozenset[str],
    sql_template: str,
) -> None:
    """解析 SQL 引用的表并校验业务域权限。SQL 无法解析抛 TableParseError。"""
    if "admin" in role_codes or not await assets_enabled(db):
        return
    tables = extract_tables(sql_template, get_settings().doris_database)
    await check_tables_allowed(db, user, role_codes, tables)


async def sync_assets(db: AsyncSession, gateway) -> dict[str, int]:
    """从 Doris 同步表清单：新表插入（无标签）、已有表刷新注释、Doris 里消失的表标失效。"""
    placeholders = ", ".join(["%s"] * len(EXCLUDED_SCHEMAS))
    sql = (
        "SELECT table_schema, table_name, table_comment "
        "FROM information_schema.tables "
        f"WHERE table_schema NOT IN ({placeholders})"
    )
    _, rows = await gateway.execute(sql, tuple(EXCLUDED_SCHEMAS))

    existing = {
        (asset.database_name.lower(), asset.table_name.lower()): asset
        for asset in (await db.scalars(select(DataAsset))).all()
    }
    now = datetime.now(UTC).replace(tzinfo=None)
    seen: set[tuple[str, str]] = set()
    added = updated = 0
    for row in rows:
        db_name = str(row.get("table_schema") or "").strip()
        table_name = str(row.get("table_name") or "").strip()
        if not db_name or not table_name:
            continue
        key = (db_name.lower(), table_name.lower())
        if key in seen:
            continue
        seen.add(key)
        comment = str(row.get("table_comment") or "")
        asset = existing.get(key)
        if asset is None:
            db.add(
                DataAsset(
                    datasource="doris",
                    database_name=db_name,
                    table_name=table_name,
                    comment=comment,
                    tags="[]",
                    active=True,
                    synced_at=now,
                )
            )
            added += 1
            continue
        if (
            asset.comment != comment
            or asset.database_name != db_name
            or asset.table_name != table_name
            or not asset.active
        ):
            updated += 1
        asset.database_name = db_name
        asset.table_name = table_name
        asset.comment = comment
        asset.active = True
        asset.synced_at = now

    inactive = 0
    for key, asset in existing.items():
        if key not in seen and asset.active:
            asset.active = False
            inactive += 1

    await db.flush()
    return {"total": len(seen), "added": added, "updated": updated, "inactive": inactive}
