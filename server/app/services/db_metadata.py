"""按数据连接类型查询表/字段元数据：Doris 走 information_schema，Oracle 走 ALL_* 视图。

开发通道（/api/dev）与数据资产同步共用，返回值统一成小写字面键的 dict。
"""

from __future__ import annotations

from app.services.connections import ConnectionConfig
from app.services.gateway import QueryExecutor

# 非业务库（dbt 测试结果、基准、演示、临时库）不进入数据资产清单
EXCLUDED_SCHEMAS = (
    "information_schema",
    "mysql",
    "__internal_schema",
    "sys",
    "benchmark_db",
    "test_failures",
    "test_db",
    "demo",
    "mj_chat",
    "tmp",
)

# Oracle 系统账号模式，不进入清单
ORACLE_EXCLUDED_SCHEMAS = (
    "SYS",
    "SYSTEM",
    "OUTLN",
    "XDB",
    "DBSNMP",
    "WMSYS",
    "CTXSYS",
    "MDSYS",
    "ORDSYS",
    "ORDDATA",
    "OLAPSYS",
    "LBACSYS",
    "AUDSYS",
    "APPQOSSYS",
    "DVSYS",
    "GSMADMIN_INTERNAL",
    "APEX_PUBLIC_USER",
)


def _bind(params: list, placeholders: list[str], value: object, dialect: str) -> str:
    params.append(value)
    placeholder = f":{len(params)}" if dialect == "oracle" else "%s"
    placeholders.append(placeholder)
    return placeholder


async def fetch_tables(
    gateway: QueryExecutor,
    connection: ConnectionConfig,
    database: str | None = None,
    keyword: str | None = None,
    limit: int = 2000,
) -> list[dict]:
    """列出该连接可访问的表，返回 [{database, table, comment}]。"""
    params: list = []
    dialect = connection.dialect

    if connection.type == "oracle":
        placeholders = []
        for schema in ORACLE_EXCLUDED_SCHEMAS:
            _bind(params, placeholders, schema, dialect)
        sql = (
            'SELECT owner AS "database", table_name AS "table", comments AS "comment" '
            "FROM all_tab_comments "
            f"WHERE owner NOT IN ({', '.join(placeholders)}) "
            "AND table_type IN ('TABLE', 'VIEW') "
            "AND table_name NOT LIKE 'BIN$%'"
        )
        if database:
            sql += f" AND owner = {_bind(params, [], database.strip().upper(), dialect)}"
        if keyword:
            sql += (
                " AND UPPER(table_name) LIKE "
                f"{_bind(params, [], f'%{keyword.strip().upper()}%', dialect)}"
            )
        sql += f" ORDER BY owner, table_name FETCH FIRST {limit} ROWS ONLY"
    else:
        placeholders = []
        for schema in EXCLUDED_SCHEMAS:
            _bind(params, placeholders, schema, dialect)
        sql = (
            "SELECT table_schema, table_name, table_comment "
            "FROM information_schema.tables "
            f"WHERE table_schema NOT IN ({', '.join(placeholders)})"
        )
        if database:
            sql += f" AND table_schema = {_bind(params, [], database, dialect)}"
        if keyword:
            sql += f" AND table_name LIKE {_bind(params, [], f'%{keyword}%', dialect)}"
        sql += f" ORDER BY table_schema, table_name LIMIT {limit}"

    _, rows = await gateway.execute(sql, tuple(params), connection)
    return [
        {
            "database": row.get("table_schema") or row.get("database"),
            "table": row.get("table_name") or row.get("table"),
            "comment": row.get("table_comment") or row.get("comment") or "",
        }
        for row in rows
    ]


async def fetch_columns(
    gateway: QueryExecutor,
    connection: ConnectionConfig,
    database: str,
    table: str,
) -> list[dict]:
    """查看表字段，返回 [{name, type, nullable, comment}]。"""
    if connection.type == "oracle":
        owner = database.strip().upper()
        name = table.strip().upper()
        sql = (
            'SELECT c.column_name AS "column_name", c.data_type AS "data_type", '
            'c.nullable AS "is_nullable", m.comments AS "column_comment" '
            "FROM all_tab_columns c "
            "LEFT JOIN all_col_comments m ON m.owner = c.owner "
            "AND m.table_name = c.table_name AND m.column_name = c.column_name "
            "WHERE c.owner = :1 AND c.table_name = :2 "
            "ORDER BY c.column_id"
        )
        _, rows = await gateway.execute(sql, (owner, name), connection)
    else:
        sql = (
            "SELECT column_name, data_type, is_nullable, column_comment "
            "FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s "
            "ORDER BY ordinal_position"
        )
        _, rows = await gateway.execute(sql, (database, table), connection)

    return [
        {
            "name": row.get("column_name") or row.get("name"),
            "type": row.get("data_type") or row.get("type"),
            "nullable": str(row.get("is_nullable") or "").upper() in {"YES", "Y"},
            "comment": row.get("column_comment") or row.get("comment") or "",
        }
        for row in rows
    ]
