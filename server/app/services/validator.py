"""SQL 校验与编译：黑名单、多语句阻断、分页改写、行级过滤注入（按数据库方言分支）。

方言（dialect）：
- mysql（Doris）：分页尾部 LIMIT n；绑定占位符 %s
- oracle：分页尾部 FETCH FIRST n ROWS ONLY（12c+）；绑定占位符 :1, :2（按参数顺序编号）

安全原则：
- 浏览器永不接触 SQL；SQL 来自平台托管的报表配置
- 表级权限交给数据连接的只读账号本身（库里有没有、授没授权由账号决定）
- DML/DDL 关键字一律拒绝
- 行级过滤使用参数化绑定，禁止字符串拼接
- 用户未配置行级属性时按全部数据处理（当前平台未启用数据权限）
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
ORACLE_FETCH_TAIL = re.compile(
    r"\bfetch\s+(?:first|next)\s+(\d+)\s+rows?\s+only\s*$", re.IGNORECASE
)
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class QueryValidationError(ValueError):
    """SQL 校验不通过（表越权、黑名单、缺参数等），对外返回 400。"""


@dataclass
class CompiledQuery:
    sql: str
    params: tuple


def strip_comments(sql: str) -> str:
    """去掉 -- 与 /* */ 注释，避免注释绕过关键字检测；字符串字面量内的符号原样保留。"""
    out: list[str] = []
    i, n = 0, len(sql)
    quote = ""
    while i < n:
        ch = sql[i]
        if quote:
            out.append(ch)
            if ch == quote:
                if i + 1 < n and sql[i + 1] == quote:
                    out.append(quote)
                    i += 2
                    continue
                quote = ""
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            out.append(" ")
            if j == -1:
                break
            i = j
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            if j != -1:
                out.append(" ")
                i = j + 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _check_blocked_keywords(sql: str) -> None:
    hit = BLOCKED_KEYWORDS.search(sql)
    if hit:
        raise QueryValidationError(f"SQL 包含禁止的关键字: {hit.group(0).upper()}")


def _check_single_statement(sql: str) -> None:
    """只允许单条语句；单引号字符串字面量（含 '' 转义）里的分号不是语句分隔符。"""
    body = sql.strip().rstrip(";")
    in_quote = False
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "'":
            if in_quote and i + 1 < len(body) and body[i + 1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif ch == ";" and not in_quote:
            raise QueryValidationError("禁止多语句执行")
        i += 1
    if in_quote:
        raise QueryValidationError("SQL 存在未闭合的字符串字面量")


def _enforce_limit(sql: str, limit: int, dialect: str = "mysql") -> str:
    if dialect == "oracle":
        tail = ORACLE_FETCH_TAIL.search(sql)
        if tail is None:
            return f"{sql} FETCH FIRST {limit} ROWS ONLY"
        if int(tail.group(1)) > limit:
            return sql[: tail.start(1)] + str(limit) + sql[tail.end(1) :]
        return sql
    tail = LIMIT_TAIL.search(sql)
    if tail is None:
        return f"{sql} LIMIT {limit}"
    if int(tail.group(1)) > limit:
        return sql[: tail.start(1)] + str(limit)
    return sql


class _ParamSink:
    """按方言生成绑定占位符并按顺序收集参数值。"""

    def __init__(self, dialect: str = "mysql") -> None:
        self.dialect = dialect
        self.values: list = []

    def add(self, value: object) -> str:
        self.values.append(value)
        if self.dialect == "oracle":
            return f":{len(self.values)}"
        return "%s"


def _attr_key(source: str) -> str:
    """把 "user.attribute.dept_id" 规范为 "dept_id"。"""
    return source.rsplit(".", 1)[-1]


def _inject_row_filters(
    sql: str,
    row_filters: list[dict],
    user_attrs: dict[str, str],
    sink: _ParamSink,
    bypass: bool = False,
) -> str:
    """把 {{row_filter:field}} 替换为参数化 IN 条件。

    - 属性值 ALL 或缺省表示豁免（替换 1=1）；当前平台未启用数据权限
    - 支持逗号分隔多值
    - bypass=True 时整体豁免：开发者/分享链接按全量数据取数
    """
    by_field = {rf["field"]: rf for rf in row_filters}

    def replace(match: re.Match) -> str:
        field = match.group(1)
        if not IDENTIFIER.match(field):
            raise QueryValidationError(f"非法过滤字段: {field}")
        if bypass:
            return "1=1"
        rule = by_field.get(field)
        if rule is None:
            raise QueryValidationError(f"SQL 使用了未声明的行级过滤字段: {field}")

        value = str(user_attrs.get(_attr_key(rule["source"])) or "").strip()
        if value == "" or value.upper() == "ALL":
            return "1=1"

        values = [v.strip() for v in str(value).split(",") if v.strip()]
        placeholders = ", ".join(sink.add(v) for v in values)
        return f"{field} IN ({placeholders})"

    return ROW_FILTER_PLACEHOLDER.sub(replace, sql)


def _bind_params(sql: str, params: dict, sink: _ParamSink) -> str:
    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key not in params:
            raise QueryValidationError(f"缺少查询参数: {key}")
        value = params[key]
        if isinstance(value, (dict, list)):
            raise QueryValidationError(f"参数类型不支持: {key}")
        return sink.add(value)

    return PARAM_PLACEHOLDER.sub(replace, sql)


def compile_query(
    sql_template: str,
    params: dict,
    row_filters: list[dict] | None,
    user_attrs: dict[str, str],
    limit: int = 5000,
    *,
    bypass_row_filters: bool = False,
    dialect: str = "mysql",
) -> CompiledQuery:
    """把报表配置中的 SQL 模板编译为可执行 SQL + 参数。

    流程：去注释 → 行级过滤注入 → 参数绑定 → 关键字黑名单 → 单语句 → 强制分页。
    bypass_row_filters 供分享链接使用：开发者权限即全部数据，行级占位符一律按 1=1 处理。
    dialect 由数据连接类型决定（mysql=Doris，oracle=Oracle 12c+）。
    """
    sql = strip_comments(sql_template).strip()
    if not sql:
        raise QueryValidationError("SQL 为空")

    sink = _ParamSink(dialect)
    sql = _inject_row_filters(sql, row_filters or [], user_attrs, sink, bypass=bypass_row_filters)
    sql = _bind_params(sql, params, sink)

    _check_blocked_keywords(sql)
    _check_single_statement(sql)
    sql = _enforce_limit(sql, limit, dialect)

    return CompiledQuery(sql=sql, params=tuple(sink.values))


def prepare_live_sql(sql_template: str, limit: int = 5000, dialect: str = "mysql") -> str:
    """开发通道的直接 SQL：去注释 → 关键字黑名单 → 单语句 → 强制分页。

    与报表模板不同，这里没有行级过滤与参数占位符，权限完全交给数据连接只读账号。
    """
    sql = strip_comments(sql_template).strip()
    if not sql:
        raise QueryValidationError("SQL 为空")
    _check_blocked_keywords(sql)
    _check_single_statement(sql)
    return _enforce_limit(sql, limit, dialect)


def validate_sql_template(
    sql_template: str,
    declared_params: list[str],
    declared_row_fields: set[str],
) -> None:
    """保存期校验（不连库）：无 DML/DDL、单语句、占位符已声明。

    表与列的可用性交给 Doris 只读账号：保存期不连库，避免把元数据快照耦合进平台。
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

    _check_blocked_keywords(sql)
    _check_single_statement(sql)
