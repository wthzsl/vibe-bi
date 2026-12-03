"""测试夹具：构造 mini dbt manifest/catalog，供解析与 CLI 测试使用。"""

import json
from pathlib import Path

import pytest


def _model(
    name: str,
    schema: str,
    tags: list[str],
    description: str = "",
    columns: dict | None = None,
    enabled: bool = True,
) -> dict:
    return {
        "name": name,
        "resource_type": "model",
        "database": "example_dw",
        "schema": schema,
        "description": description,
        "tags": tags,
        "config": {"enabled": enabled, "materialized": "overwrite"},
        "columns": columns or {},
    }


MINI_MANIFEST = {
    "nodes": {
        "model.pkg.ads_sales": _model(
            "ads_sales",
            "ads",
            ["ads"],
            "销售看板表",
            {
                "dt": {"name": "dt", "description": "统计日期"},
                "dept_id": {"name": "dept_id", "description": "部门ID"},
                "amt": {"name": "amt", "description": "销售金额"},
            },
        ),
        "model.pkg.dws_orders": _model(
            "dws_orders",
            "dws",
            ["dws"],
            "订单汇总",
            {"order_id": {"name": "order_id", "description": "订单号"}},
        ),
        "model.pkg.dwd_raw": _model("dwd_raw", "dwd", ["dwd"], "明细层，不开放"),
        "model.pkg.disabled_model": _model(
            "disabled_model", "ads", ["ads"], "已禁用", enabled=False
        ),
        "seed.pkg.dim_seed": {
            "name": "dim_seed",
            "resource_type": "seed",
            "schema": "dim",
            "tags": ["ads"],
        },
    }
}

MINI_CATALOG = {
    "nodes": {
        "model.pkg.ads_sales": {
            "columns": {
                "dt": {"type": "DATE"},
                "dept_id": {"type": "VARCHAR(64)"},
                "amt": {"type": "DECIMAL(18, 2)"},
            }
        }
    }
}


@pytest.fixture()
def dbt_project(tmp_path: Path) -> Path:
    """构造一个含 target/manifest.json 与 catalog.json 的假 dbt 项目目录。"""
    target = tmp_path / "target"
    target.mkdir()
    (target / "manifest.json").write_text(
        json.dumps(MINI_MANIFEST, ensure_ascii=False), encoding="utf-8"
    )
    (target / "catalog.json").write_text(
        json.dumps(MINI_CATALOG, ensure_ascii=False), encoding="utf-8"
    )
    return tmp_path
