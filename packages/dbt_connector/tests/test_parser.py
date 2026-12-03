"""解析器测试：tag 过滤、禁用模型、列描述与类型、表名格式。"""

from pathlib import Path

from dbt_connector.parser import parse_manifest


def test_parse_filters_by_tags(dbt_project: Path) -> None:
    models = parse_manifest(dbt_project / "target" / "manifest.json", allowed_tags=["ads", "dws"])
    names = [m.name for m in models]
    assert names == ["ads_sales", "dws_orders"]
    assert "dwd_raw" not in names


def test_disabled_model_excluded(dbt_project: Path) -> None:
    models = parse_manifest(dbt_project / "target" / "manifest.json", allowed_tags=["ads", "dws"])
    assert "disabled_model" not in [m.name for m in models]


def test_non_model_resources_excluded(dbt_project: Path) -> None:
    models = parse_manifest(dbt_project / "target" / "manifest.json", allowed_tags=["ads"])
    assert "dim_seed" not in [m.name for m in models]


def test_columns_with_description_and_catalog_type(dbt_project: Path) -> None:
    models = parse_manifest(
        dbt_project / "target" / "manifest.json",
        allowed_tags=["ads"],
        catalog_path=dbt_project / "target" / "catalog.json",
    )
    ads = next(m for m in models if m.name == "ads_sales")
    cols = {c.name: c for c in ads.columns}
    assert cols["dt"].description == "统计日期"
    assert cols["dt"].data_type == "DATE"
    assert cols["amt"].description == "销售金额"
    assert cols["amt"].data_type == "DECIMAL(18, 2)"


def test_table_name_format(dbt_project: Path) -> None:
    models = parse_manifest(dbt_project / "target" / "manifest.json", allowed_tags=["ads"])
    assert models[0].table_name == "ads.ads_sales"


def test_no_tags_returns_all_enabled_models(dbt_project: Path) -> None:
    models = parse_manifest(dbt_project / "target" / "manifest.json", allowed_tags=None)
    names = [m.name for m in models]
    assert "dwd_raw" in names
    assert "disabled_model" not in names
