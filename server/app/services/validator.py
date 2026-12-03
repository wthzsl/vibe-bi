"""SQL 校验与编译：白名单、黑名单、多语句阻断、强制 LIMIT、行级过滤注入。

安全原则：
- 浏览器永不接触 SQL；SQL 来自平台托管的报表配置
- 表名必须在 dbt 白名单内；DML/DDL 关键字一律拒绝
- 行级过滤使用参数化绑定（%s），禁止字符串拼接
- 用户缺少行级属性时直接拒绝查询（宁可报错不可越权）
"""

from __future__ import annotations

import re
from dataclasses import dataclass

BLOCKED_KEYWORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|replace\s+into)\b",
    re.IGNORECASE,
)
TABLE_REF = re.compile(r"\b(?:from|join)\s+([`\"\w][`\"\w.]*)", re.IGNORECASE)
ROW_FILTER_PLACEHOLDER = re.compile(r"\{\{\s*row_filter:(\w+)\s*\}\}")
PARAM_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")
LIMIT_TAIL = re.compile(r"\blimit\s+(\d+)\s*$", re.IGNORECASE)
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class QueryValidationError(ValueError):
    """SQL 校验不通过（表越权、黑名单、缺参数等），对外返回 400。"""


@dataclass
class CompiledQuery:
    sql: str
    params: tuple


def strip_comments(sql: str) -> str:
    """去掉 -- 与 /* */ 注释，避免注释绕过关键字检测。"""
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", " ", sql)


def _extract_tables(sql: str) -> list[str]:
    tables: list[str] = []
    for match in TABLE_REF.finditer(sql):
        name = match.group(1).strip().strip('`"')
        if name and name not in tables:
            tables.append(name)
    return tables


def _check_tables(sql: str, whitelist: dict) -> None:
    allowed: dict[str, list[str]] = whitelist.get("tables", {})
    # 允许 schema.name 全名，也允许唯一命中的短表名
    short_names = {full.split(".", 1)[1]: full for full in allowed}
    for table in _extract_tables(sql):
        if table in allowed:
            continue
        if "." not in table and table in short_names:
            continue
        raise QueryValidationError(f"表不在白名单内: {table}")


def _check_blocked_keywords(sql: str) -> None:
    hit = BLOCKED_KEYWORDS.search(sql)
    if hit:
        raise QueryValidationError(f"SQL 包含禁止的关键字: {hit.group(0).upper()}")


def _check_single_statement(sql: str) -> None:
    if ";" in sql.strip().rstrip(";"):
        raise QueryValidationError("禁止多语句执行")


def _enforce_limit(sql: str, limit: int) -> str:
    tail = LIMIT_TAIL.search(sql)
    if tail is None:
        return f"{sql} LIMIT {limit}"
    if int(tail.group(1)) > limit:
        return sql[: tail.start(1)] + str(limit)
    return sql


def _attr_key(source: str) -> str:
    """把 "user.attribute.dept_id" 规范为 "dept_id"。"""
    return source.rsplit(".", 1)[-1]


def _inject_row_filters(
    sql: str,
    row_filters: list[dict],
    user_attrs: dict[str, str],
) -> tuple[str, list]:
    """把 {{row_filter:field}} 替换为参数化 IN 条件。

    - 属性值 ALL 表示豁免（替换 1=1）
    - 属性缺失直接拒绝（不可越权）
    - 支持逗号分隔多值
    """
    by_field = {rf["field"]: rf for rf in row_filters}
    bound: list = []

    def replace(match: re.Match) -> str:
        field = match.group(1)
        if not IDENTIFIER.match(field):
            raise QueryValidationError(f"非法过滤字段: {field}")
        rule = by_field.get(field)
        if rule is None:
            raise QueryValidationError(f"SQL 使用了未声明的行级过滤字段: {field}")

        value = user_attrs.get(_attr_key(rule["source"]))
        if value is None or str(value).strip() == "":
            raise QueryValidationError(f"当前用户缺少行级权限属性: {_attr_key(rule['source'])}")
        if str(value).strip().upper() == "ALL":
            return "1=1"

        values = [v.strip() for v in str(value).split(",") if v.strip()]
        bound.extend(values)
        placeholders = ", ".join(["%s"] * len(values))
        return f"{field} IN ({placeholders})"

    return ROW_FILTER_PLACEHOLDER.sub(replace, sql), bound


def _bind_params(sql: str, params: dict) -> tuple[str, list]:
    bound: list = []

    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key not in params:
            raise QueryValidationError(f"缺少查询参数: {key}")
        value = params[key]
        if isinstance(value, (dict, list)):
            raise QueryValidationError(f"参数类型不支持: {key}")
        bound.append(value)
        return "%s"

    return PARAM_PLACEHOLDER.sub(replace, sql), bound


def compile_query(
    sql_template: str,
    params: dict,
    row_filters: list[dict] | None,
    user_attrs: dict[str, str],
    whitelist: dict,
    limit: int = 5000,
) -> CompiledQuery:
    """把报表配置中的 SQL 模板编译为可执行 SQL + 参数。

    流程：去注释 → 行级过滤注入 → 参数绑定 → 表白名单 → 关键字黑名单 → 单语句 → 强制 LIMIT。
    """
    sql = strip_comments(sql_template).strip()
    if not sql:
        raise QueryValidationError("SQL 为空")

    sql, row_params = _inject_row_filters(sql, row_filters or [], user_attrs)
    sql, bound_params = _bind_params(sql, params)

    _check_tables(sql, whitelist)
    _check_blocked_keywords(sql)
    _check_single_statement(sql)
    sql = _enforce_limit(sql, limit)

    return CompiledQuery(sql=sql, params=tuple(row_params + bound_params))


def validate_sql_template(
    sql_template: str,
    declared_params: list[str],
    declared_row_fields: set[str],
    whitelist: dict,
) -> None:
    """保存期校验（不连库）：表在白名单、无 DML/DDL、单语句、占位符已声明。

    列级校验依赖 Doris 元数据，放到 M9 的 SQL 静态检查里做。
    """
    sql = strip_comments(sql_template).strip()
    if not sql:
        raise QueryValidationError("SQL 为空")

    for match in ROW_FILTER_PLACEHOLDER.finditer(sql):
        field = match.group(1)
        if field not in declared_row_fields:
            raise QueryValidationError(f"SQL 使用了未声明的行级过滤字段: {field}")

    sql = ROW_FILTER_PLACEHOLDER.sub("1=1", sql)
    declared = set(declared_params)
    for match in PARAM_PLACEHOLDER.finditer(sql):
        key = match.group(1)
        if key not in declared:
            raise QueryValidationError(f"SQL 占位符未在 params 声明: {key}")
    sql = PARAM_PLACEHOLDER.sub("%s", sql)

    _check_tables(sql, whitelist)
    _check_blocked_keywords(sql)
    _check_single_statement(sql)
