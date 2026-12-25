"""M4 验收：报表资产 manifest 模型校验 + JSON Schema 导出。"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.dashboard import DashboardConfig

VALID = {
    "name": "销售报表",
    "models": ["ads.ads_sales"],
    "queries": {
        "q_sales": {
            "sql": (
                "SELECT dept_id, SUM(amt) AS total FROM ads.ads_sales "
                "WHERE {{row_filter:dept_id}} AND dt >= {{start}} GROUP BY dept_id"
            ),
            "params": ["start"],
            "cache_ttl": 60,
        }
    },
    "row_filters": [{"field": "dept_id", "source": "user.attribute.dept_id"}],
}


def _config(**overrides) -> DashboardConfig:
    data = {**VALID, **overrides}
    return DashboardConfig.model_validate(data)


def test_valid_config_passes() -> None:
    config = _config()
    assert config.entry == "index.html"
    assert config.models == ["ads.ads_sales"]


def test_layout_fields_rejected() -> None:
    """布局/主题/组件已下沉端侧，manifest 不再接受这些字段。"""
    for legacy in ("components", "theme", "filters"):
        with pytest.raises(ValidationError):
            _config(**{legacy: []})


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError):
        _config(styleOverride={"color": "red"})


def test_sql_table_must_be_in_models() -> None:
    broken = {**VALID, "models": []}
    with pytest.raises(ValidationError, match="未在 models 登记"):
        DashboardConfig.model_validate(broken)


def test_cte_and_dual_need_not_be_in_models() -> None:
    """CTE 名与 Oracle 伪表 dual 不算真实表，models 只登记真实表即可。"""
    sql = (
        "WITH p AS (SELECT 1 AS x FROM dual), "
        "base AS (SELECT a.id FROM ads.ads_sales a CROSS JOIN p) "
        "SELECT base.id FROM base"
    )
    config = _config(queries={"q": {"sql": sql, "params": []}}, models=["ads.ads_sales"])
    assert config.models == ["ads.ads_sales"]

    broken = {**VALID, "models": [], "queries": {"q": {"sql": sql, "params": []}}}
    with pytest.raises(ValidationError, match="未在 models 登记的表: ads.ads_sales"):
        DashboardConfig.model_validate(broken)


def test_undeclared_row_filter_rejected() -> None:
    queries = {
        "q": {"sql": "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:region}}", "params": []}
    }
    broken = {**VALID, "queries": queries, "row_filters": []}
    with pytest.raises(ValidationError, match="未声明的行级过滤字段"):
        DashboardConfig.model_validate(broken)


def test_undeclared_param_rejected() -> None:
    queries = {
        "q": {"sql": "SELECT dept_id FROM ads.ads_sales WHERE dt >= {{start}}", "params": []}
    }
    broken = {**VALID, "queries": queries, "row_filters": []}
    with pytest.raises(ValidationError, match="未在 params 声明"):
        DashboardConfig.model_validate(broken)


def test_bad_row_filter_source_rejected() -> None:
    broken = {**VALID, "row_filters": [{"field": "dept_id", "source": "dept_id"}]}
    with pytest.raises(ValidationError, match="user.attribute"):
        DashboardConfig.model_validate(broken)


def test_export_query_must_exist() -> None:
    broken = {**VALID, "export": {"enabled": True, "queries": ["nope"]}}
    with pytest.raises(ValidationError, match="不存在的 query"):
        DashboardConfig.model_validate(broken)


def test_entry_rejects_path_and_non_html() -> None:
    with pytest.raises(ValidationError):
        _config(entry="../secret.html")
    with pytest.raises(ValidationError):
        _config(entry="page.txt")


def test_insights_defaults_and_query_must_exist() -> None:
    config = _config(insights={"query": "q_sales", "description": "total 为销售额合计"})
    assert config.insights is not None
    assert config.insights.title == "AI 点评"
    assert config.insights.cache_ttl == 300

    with pytest.raises(ValidationError, match="insights 引用了不存在的 query"):
        _config(insights={"query": "nope", "description": "口径"})

    with pytest.raises(ValidationError):
        _config(insights={"query": "q_sales", "description": ""})


def test_schema_export_is_up_to_date() -> None:
    """JSON Schema 产物必须与模型一致，防止 skill 拿到过期约束。"""
    repo_root = Path(__file__).resolve().parents[2]
    exported = repo_root / "skill" / "references" / "dashboard.schema.json"
    assert exported.exists(), "请先执行 python scripts/export_schema.py"
    on_disk = json.loads(exported.read_text(encoding="utf-8"))
    assert on_disk == DashboardConfig.model_json_schema()
