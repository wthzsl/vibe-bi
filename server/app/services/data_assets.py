"""数据资产与标签权限：表资产标签、用户可访问标签、SQL 表名解析与范围校验。

规则：
- 资产表里没有任何有效资产（还没同步过表清单）时跳过检查，保持接入前行为
- tags 为自由标签列表（JSON 数组），管理员在数据资产页自行维护，无预置字典
- 用户属性 data_domains 缺省 / 空 / ALL = 不限：不做任何拦截，未登记 / 未打标签的表也可访问
- 仅当账号配置了可访问标签列表时才拦截：表需带任一所选标签，未打标签的表对其不可用
- 查看者不走标签检查（由报表可见范围管），只约束开发者
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import sqlglot
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp

from app.models import DataAsset, User, UserAttribute
from app.services.connections import ConnectionConfig, legacy_doris_config
from app.services.db_metadata import EXCLUDED_SCHEMAS, fetch_tables
from app.services.validator import PARAM_PLACEHOLDER, ROW_FILTER_PLACEHOLDER, strip_comments

DATA_DOMAINS_ATTR = "data_domains"

__all__ = [
    "EXCLUDED_SCHEMAS",
    "DataScopeError",
    "TableParseError",
    "assets_enabled",
    "can_use_asset",
    "check_sql_allowed",
    "check_tables_allowed",
    "extract_tables",
    "fetch_assets",
    "get_user_tag_scope",
    "normalize_tags",
    "normalize_user_tags",
    "parse_tags",
    "sync_assets",
]


class DataScopeError(ValueError):
    """查询超出当前账号的标签授权范围，对外返回 403。"""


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
    """规范化标签列表：去空、去重保序，标签内容由管理员自定。"""
    result: list[str] = []
    for tag in tags:
        cleaned = str(tag).strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def normalize_user_tags(value: str | None) -> str:
    """规范化用户数据权限属性值：空 / ALL = 不限，否则是逗号分隔的标签列表。"""
    raw = (value or "").strip()
    if raw == "" or raw.upper() == "ALL":
        return "ALL"
    tags = [part.strip() for part in raw.split(",") if part.strip()]
    deduped = list(dict.fromkeys(tags))
    return "ALL" if not deduped else ",".join(deduped)


def extract_tables(
    sql_template: str, default_database: str, dialect: str = "doris"
) -> list[tuple[str, str]]:
    """解析 SQL 引用的真实表，返回小写归一、去重后的 (库, 表) 列表。

    - 占位符先替换成可解析的字面量；CTE 名称不算真实表
    - 不带库前缀的表按默认库/模式补齐（由连接类型决定）
    - dialect 按连接类型传入：doris / oracle
    """
    sql = strip_comments(sql_template)
    sql = ROW_FILTER_PLACEHOLDER.sub("1=1", sql)
    sql = PARAM_PLACEHOLDER.sub("'x'", sql)
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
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


async def get_user_tag_scope(
    db: AsyncSession, user: User, role_codes: set[str] | frozenset[str]
) -> set[str] | None:
    """当前账号可访问的标签集合；None 表示不受限（管理员或不限）。"""
    if "admin" in role_codes:
        return None
    value = await db.scalar(
        select(UserAttribute.attr_value).where(
            UserAttribute.user_id == user.id, UserAttribute.attr_key == DATA_DOMAINS_ATTR
        )
    )
    raw = (value or "").strip()
    if raw == "" or raw.upper() == "ALL":
        # 不限：不做任何拦截校验
        return None
    return {part.strip() for part in raw.split(",") if part.strip()}


async def fetch_assets(
    db: AsyncSession, tables: list[tuple[str, str]], connection_name: str = "doris"
) -> dict[tuple[str, str], DataAsset]:
    """按数据连接名 + 小写 (库, 表) 批量取资产记录。"""
    if not tables:
        return {}
    databases = {db_name for db_name, _ in tables}
    names = {table_name for _, table_name in tables}
    rows = (
        await db.scalars(
            select(DataAsset).where(
                DataAsset.datasource == connection_name,
                func.lower(DataAsset.database_name).in_(databases),
                func.lower(DataAsset.table_name).in_(names),
            )
        )
    ).all()
    mapping: dict[tuple[str, str], DataAsset] = {}
    for asset in rows:
        mapping[(asset.database_name.lower(), asset.table_name.lower())] = asset
    return mapping


def can_use_asset(scope: set[str] | None, asset: DataAsset | None) -> bool:
    """scope=None（管理员 / 不限）不限制；其余账号需要资产有效且带任一所选标签。"""
    if scope is None:
        return True
    if asset is None or not asset.active:
        return False
    return bool(set(parse_tags(asset.tags)) & scope)


def _deny_reason(scope: set[str], db_name: str, table_name: str, asset: DataAsset | None) -> str:
    if asset is None or not asset.active:
        return f"表 {db_name}.{table_name} 未登记数据资产，仅管理员可访问"
    tags = parse_tags(asset.tags)
    if not tags:
        return f"表 {db_name}.{table_name} 未打标签，仅管理员可访问"
    return f"表 {db_name}.{table_name} 的标签（{'、'.join(tags)}）不在你可访问的标签范围内"


async def check_tables_allowed(
    db: AsyncSession,
    user: User,
    role_codes: set[str] | frozenset[str],
    tables: list[tuple[str, str]],
    connection_name: str = "doris",
) -> None:
    """校验这些表都带当前账号可访问的标签，越权抛 DataScopeError。"""
    if not tables:
        return
    scope = await get_user_tag_scope(db, user, role_codes)
    if scope is None or not await assets_enabled(db):
        return
    assets = await fetch_assets(db, tables, connection_name=connection_name)
    for db_name, table_name in tables:
        asset = assets.get((db_name, table_name))
        if not can_use_asset(scope, asset):
            raise DataScopeError(_deny_reason(scope, db_name, table_name, asset))


async def check_sql_allowed(
    db: AsyncSession,
    user: User,
    role_codes: set[str] | frozenset[str],
    sql_template: str,
    connection: ConnectionConfig | None = None,
) -> None:
    """解析 SQL 引用的表并校验标签权限。SQL 无法解析抛 TableParseError。"""
    if "admin" in role_codes or not await assets_enabled(db):
        return
    config = connection or legacy_doris_config()
    tables = extract_tables(sql_template, config.default_schema, config.parse_dialect)
    await check_tables_allowed(db, user, role_codes, tables, connection_name=config.name)


async def sync_assets(
    db: AsyncSession, gateway, connection: ConnectionConfig | None = None
) -> dict[str, int]:
    """同步表清单：新表插入（无标签）、已有表刷新注释、库里消失的表标失效（按连接隔离）。"""
    config = connection or legacy_doris_config()
    rows = await fetch_tables(gateway, config)

    existing = {
        (asset.database_name.lower(), asset.table_name.lower()): asset
        for asset in (
            await db.scalars(select(DataAsset).where(DataAsset.datasource == config.name))
        ).all()
    }
    now = datetime.now(UTC).replace(tzinfo=None)
    seen: set[tuple[str, str]] = set()
    added = updated = 0
    for row in rows:
        db_name = str(row.get("database") or "").strip()
        table_name = str(row.get("table") or "").strip()
        if not db_name or not table_name:
            continue
        key = (db_name.lower(), table_name.lower())
        if key in seen:
            continue
        seen.add(key)
        comment = str(row.get("comment") or "")
        asset = existing.get(key)
        if asset is None:
            db.add(
                DataAsset(
                    datasource=config.name,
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
