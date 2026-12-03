"""索引与 diff 测试。"""

from dbt_connector.indexer import build_models_index, build_whitelist, diff_whitelists
from dbt_connector.parser import ColumnMeta, ModelMeta


def _make_model(name: str, schema: str, cols: list[str]) -> ModelMeta:
    return ModelMeta(
        unique_id=f"model.pkg.{name}",
        name=name,
        database="example_dw",
        schema=schema,
        description=f"{name} 描述",
        tags=[schema],
        columns=[ColumnMeta(name=c, description=f"{c} 口径") for c in cols],
    )


def test_models_index_structure() -> None:
    models = [_make_model("ads_sales", "ads", ["dt", "amt"])]
    index = build_models_index(models)
    assert index["model_count"] == 1
    entry = index["models"]["ads.ads_sales"]
    assert entry["description"] == "ads_sales 描述"
    assert entry["columns"] == {"dt": "dt 口径", "amt": "amt 口径"}


def test_whitelist_version_stable_for_same_input() -> None:
    models = [_make_model("ads_sales", "ads", ["dt", "amt"])]
    w1 = build_whitelist(models)
    w2 = build_whitelist(models)
    assert w1["version"] == w2["version"]
    assert w1["tables"] == {"ads.ads_sales": ["dt", "amt"]}


def test_whitelist_version_changes_on_column_change() -> None:
    w1 = build_whitelist([_make_model("ads_sales", "ads", ["dt", "amt"])])
    w2 = build_whitelist([_make_model("ads_sales", "ads", ["dt", "amt", "qty"])])
    assert w1["version"] != w2["version"]


def test_diff_detects_table_and_column_changes() -> None:
    old = build_whitelist(
        [
            _make_model("ads_sales", "ads", ["dt", "amt"]),
            _make_model("dws_old", "dws", ["id"]),
        ]
    )
    new = build_whitelist(
        [
            _make_model("ads_sales", "ads", ["dt", "amt", "qty"]),
            _make_model("dws_new", "dws", ["id"]),
        ]
    )
    diff = diff_whitelists(old, new)
    assert diff["has_changes"] is True
    assert diff["tables_added"] == ["dws.dws_new"]
    assert diff["tables_removed"] == ["dws.dws_old"]
    assert diff["columns_changed"]["ads.ads_sales"] == {"added": ["qty"], "removed": []}


def test_diff_no_changes() -> None:
    w = build_whitelist([_make_model("ads_sales", "ads", ["dt"])])
    diff = diff_whitelists(w, w)
    assert diff["has_changes"] is False


def test_diff_from_empty_old() -> None:
    w = build_whitelist([_make_model("ads_sales", "ads", ["dt"])])
    diff = diff_whitelists(None, w)
    assert diff["tables_added"] == ["ads.ads_sales"]
    assert diff["has_changes"] is True
