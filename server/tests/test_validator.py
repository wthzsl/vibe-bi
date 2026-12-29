"""M3 验收：SQL 编译与安全校验（黑名单/多语句/LIMIT/行级过滤/开发通道）。"""

import pytest

from app.services.validator import (
    QueryValidationError,
    compile_query,
    prepare_live_sql,
)

ROW_FILTERS = [{"field": "dept_id", "source": "user.attribute.dept_id"}]


def _compile(sql: str, params: dict | None = None, attrs: dict | None = None, row_filters=None):
    return compile_query(
        sql_template=sql,
        params=params or {},
        row_filters=row_filters if row_filters is not None else ROW_FILTERS,
        user_attrs=attrs if attrs is not None else {"dept_id": "D001"},
        limit=5000,
    )


def test_any_table_passes_compile() -> None:
    """表级权限交给 Doris 只读账号：编译期不再拦截未登记的表。"""
    q = _compile("SELECT k FROM any_schema.any_table WHERE {{row_filter:dept_id}}")
    assert "any_schema.any_table" in q.sql


def test_join_tables_pass_compile() -> None:
    q = _compile(
        "SELECT s.dept_id FROM ads.ads_sales s "
        "JOIN private.bad_table b ON 1=1 WHERE {{row_filter:dept_id}}"
    )
    assert "private.bad_table" in q.sql


def test_blocked_keyword_rejected() -> None:
    with pytest.raises(QueryValidationError, match="关键字"):
        _compile("DELETE FROM ads.ads_sales")


def test_blocked_keyword_in_comment_stripped() -> None:
    # 注释中的关键字被剥离，不误伤
    q = _compile(
        "SELECT dept_id FROM ads.ads_sales -- 不要 delete 数据\nWHERE {{row_filter:dept_id}}"
    )
    assert "delete" not in q.sql.lower()


def test_multi_statement_rejected() -> None:
    with pytest.raises(QueryValidationError, match="多语句"):
        _compile("SELECT dept_id FROM ads.ads_sales; SELECT 1")


def test_semicolon_inside_string_literal_allowed() -> None:
    # listagg(..., ';') 这类字符串字面量里的分号不是语句分隔符
    q = _compile(
        "SELECT LISTAGG(name, ';') WITHIN GROUP (ORDER BY name) FROM t WHERE {{row_filter:dept_id}}"
    )
    assert "LISTAGG(name, ';')" in q.sql


def test_doubled_quote_does_not_open_string() -> None:
    # 字面量里的 '' 转义不结束字符串，随后的分号仍属字面量
    q = _compile("SELECT 'it''s;still text' AS v FROM t WHERE {{row_filter:dept_id}}")
    assert "'it''s;still text'" in q.sql


def test_dashes_inside_string_literal_not_stripped() -> None:
    # 字面量里的 -- 不是注释起始，不能把后续引号/分号吞掉
    q = _compile(
        "SELECT a || '---' || b AS v, listagg(c, ';') WITHIN GROUP (ORDER BY c) AS s "
        "FROM t WHERE {{row_filter:dept_id}}"
    )
    assert "'---'" in q.sql
    assert "listagg(c, ';')" in q.sql.lower()


def test_block_comment_inside_string_literal_not_stripped() -> None:
    q = _compile("SELECT '/* keep */' AS v FROM t WHERE {{row_filter:dept_id}}")
    assert "'/* keep */'" in q.sql


def test_unclosed_string_literal_rejected() -> None:
    with pytest.raises(QueryValidationError, match="未闭合"):
        _compile("SELECT 'oops FROM t WHERE {{row_filter:dept_id}}")


def test_limit_appended_when_missing() -> None:
    q = _compile("SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}}")
    assert q.sql.endswith("LIMIT 5000")


def test_limit_downgraded_when_too_large() -> None:
    q = _compile("SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}} LIMIT 99999")
    assert q.sql.endswith("LIMIT 5000")


def test_limit_preserved_when_smaller() -> None:
    q = _compile("SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}} LIMIT 100")
    assert q.sql.endswith("LIMIT 100")


def test_row_filter_injected_parametrized() -> None:
    q = _compile(
        "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}} AND dt >= {{start}}",
        params={"start": "2026-10-01"},
    )
    assert "dept_id IN (%s)" in q.sql
    assert q.params == ("D001", "2026-10-01")


def test_row_filter_multi_value() -> None:
    q = _compile(
        "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}}",
        attrs={"dept_id": "D001,D002"},
    )
    assert "dept_id IN (%s, %s)" in q.sql
    assert q.params == ("D001", "D002")


def test_row_filter_all_exempt() -> None:
    q = _compile(
        "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}}",
        attrs={"dept_id": "ALL"},
    )
    assert "1=1" in q.sql


def test_missing_attr_treated_as_all() -> None:
    # 未配置数据范围按全部数据处理（当前平台未启用数据权限）
    q = _compile("SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}}", attrs={})
    assert "1=1" in q.sql


def test_bypass_row_filters_uses_full_data() -> None:
    # 分享链接按生成人（开发者）全量权限取数：占位符一律豁免
    q = compile_query(
        sql_template="SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}}",
        params={},
        row_filters=ROW_FILTERS,
        user_attrs={"dept_id": "D001"},
        bypass_row_filters=True,
    )
    assert "1=1" in q.sql
    assert "dept_id IN" not in q.sql


def test_undeclared_row_filter_denied() -> None:
    with pytest.raises(QueryValidationError, match="未声明"):
        _compile("SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:region}}")


def test_missing_param_denied() -> None:
    with pytest.raises(QueryValidationError, match="缺少查询参数"):
        _compile(
            "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}} AND dt >= {{start}}"
        )


def test_dict_param_denied() -> None:
    with pytest.raises(QueryValidationError, match="参数类型"):
        _compile(
            "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}} AND dt >= {{start}}",
            params={"start": {"bad": "value"}},
        )


# --- 开发通道（裸 SQL）：无行级过滤，只剩关键字/单语句/LIMIT ---


def test_live_sql_appends_limit() -> None:
    assert prepare_live_sql("SELECT 1", 200).endswith("LIMIT 200")


def test_live_sql_downgrades_limit() -> None:
    assert prepare_live_sql("SELECT 1 LIMIT 99999", 200).endswith("LIMIT 200")


def test_live_sql_blocks_dml() -> None:
    with pytest.raises(QueryValidationError, match="关键字"):
        prepare_live_sql("UPDATE ads.ads_sales SET amt = 0", 200)


def test_live_sql_blocks_multi_statement() -> None:
    with pytest.raises(QueryValidationError, match="多语句"):
        prepare_live_sql("SELECT 1; SELECT 2", 200)
