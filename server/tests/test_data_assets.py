"""数据资产与标签权限验收：SQL 表解析、资产同步打标、按标签拦截。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token
from app.main import app
from app.models import DataAsset, UserAttribute
from app.services import data_assets
from app.services.gateway import FakeGateway, get_gateway

TABLE_ROWS = [
    {"table_schema": "ads", "table_name": "example_fin", "table_comment": "财务示例表"},
    {"table_schema": "ads", "table_name": "example_qua", "table_comment": "质量示例表"},
    {"table_schema": "dwd", "table_name": "dim_example_date", "table_comment": "日期维度"},
]


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(rows=list(TABLE_ROWS), columns=["value"])


@pytest.fixture()
def wired(client: AsyncClient, fake_gateway: FakeGateway):
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    return client


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _set_scope(db_session, user, value: str) -> None:
    db_session.add(UserAttribute(user_id=user.id, attr_key="data_domains", attr_value=value))
    await db_session.commit()


async def _seed_assets(db_session) -> None:
    rows = [
        DataAsset(
            database_name="ads",
            table_name="example_fin",
            comment="财务示例表",
            tags='["FIN", "核心指标"]',
        ),
        DataAsset(
            database_name="ads",
            table_name="example_qua",
            comment="质量示例表",
            tags='["QUA"]',
        ),
        DataAsset(
            database_name="dwd",
            table_name="dim_example_date",
            comment="日期维度",
            tags='["OTHER"]',
        ),
    ]
    db_session.add_all(rows)
    await db_session.commit()


def _config(table: str, models: list[str] | None = None, name: str = "示例报表") -> dict:
    return {
        "name": name,
        "models": models if models is not None else [table],
        "queries": {"q1": {"sql": f"SELECT * FROM {table}", "params": []}},
    }


def test_extract_tables_handles_cte_join_and_placeholders() -> None:
    sql = (
        "WITH base AS (SELECT * FROM ads.example_sales "
        "WHERE {{row_filter:dept_id}} AND dt >= {{start}}) "
        "SELECT * FROM base JOIN dwd.dim_example_date d ON base.dt = d.dt"
    )
    tables = data_assets.extract_tables(sql, "ods")
    assert set(tables) == {("ads", "example_sales"), ("dwd", "dim_example_date")}


def test_extract_tables_default_database_and_bad_sql() -> None:
    assert data_assets.extract_tables("SELECT * FROM example_sales", "ads") == [
        ("ads", "example_sales")
    ]
    assert data_assets.extract_tables("SELECT 1 AS x", "ads") == []
    with pytest.raises(data_assets.TableParseError):
        data_assets.extract_tables("SELECT FROM WHERE", "ads")


def test_normalize_tags_and_user_scope() -> None:
    assert data_assets.normalize_tags(["FIN", " 核心指标 ", "FIN"]) == ["FIN", "核心指标"]
    assert data_assets.normalize_tags(["核心指标"]) == ["核心指标"]
    assert data_assets.normalize_tags([]) == []

    assert data_assets.normalize_user_tags("") == "ALL"
    assert data_assets.normalize_user_tags("all") == "ALL"
    assert data_assets.normalize_user_tags("FIN, QUA") == "FIN,QUA"
    assert data_assets.normalize_user_tags("FIN,FIN") == "FIN"
    assert data_assets.normalize_user_tags("NOPE") == "NOPE"


async def test_admin_sync_and_tag_assets(
    wired: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    admin = await make_user("admin_assets", "admin")
    headers = _h(create_access_token(admin.id))

    synced = await wired.post("/api/admin/data-assets/sync", headers=headers)
    assert synced.status_code == 200
    assert synced.json() == {"total": 3, "added": 3, "updated": 0, "inactive": 0}
    sync_sql, sync_params = fake_gateway.calls[-1]
    assert "NOT IN" in sync_sql
    assert "benchmark_db" in sync_params

    listed = await wired.get("/api/admin/data-assets", headers=headers)
    assert listed.json()["total"] == 3
    assert all(item["tags"] == [] for item in listed.json()["items"])

    empty_tags_before = await wired.get("/api/admin/asset-tags", headers=headers)
    assert empty_tags_before.status_code == 200
    assert empty_tags_before.json() == []

    tagged = await wired.put(
        "/api/admin/data-assets/tags",
        json={"tables": [{"database": "ads", "table": "EXAMPLE_FIN"}], "tags": ["FIN", "核心指标"]},
        headers=headers,
    )
    assert tagged.status_code == 200
    assert tagged.json() == {"updated": 1, "tags": ["FIN", "核心指标"]}

    cleared = await wired.put(
        "/api/admin/data-assets/tags",
        json={"tables": [{"database": "ads", "table": "example_qua"}], "tags": []},
        headers=headers,
    )
    assert cleared.status_code == 200
    assert cleared.json() == {"updated": 1, "tags": []}

    missing = await wired.put(
        "/api/admin/data-assets/tags",
        json={"tables": [{"database": "ads", "table": "not_exists"}], "tags": ["QUA"]},
        headers=headers,
    )
    assert missing.status_code == 404

    asset_tags = await wired.get("/api/admin/asset-tags", headers=headers)
    assert asset_tags.status_code == 200
    assert asset_tags.json() == ["FIN", "核心指标"]

    # 再次同步：一张表从 Doris 消失 → 标失效；已有标签保留
    fake_gateway.rows = TABLE_ROWS[:2]
    resynced = await wired.post("/api/admin/data-assets/sync", headers=headers)
    assert resynced.json()["total"] == 2
    assert resynced.json()["inactive"] == 1
    active = await wired.get("/api/admin/data-assets", headers=headers)
    assert active.json()["total"] == 2
    everything = await wired.get("/api/admin/data-assets?include_inactive=true", headers=headers)
    assert everything.json()["total"] == 3
    fin_item = next(i for i in everything.json()["items"] if i["table"] == "example_fin")
    assert fin_item["tags"] == ["FIN", "核心指标"]


async def test_admin_attributes_normalizes_data_scope(wired: AsyncClient, make_user) -> None:
    admin = await make_user("admin_attr", "admin")
    target = await make_user("sample.target", "developer")
    headers = _h(create_access_token(admin.id))
    url = f"/api/admin/users/{target.id}/attributes"

    ok = await wired.put(url, json={"attributes": {"data_domains": "FIN, QUA"}}, headers=headers)
    assert ok.status_code == 200
    assert ok.json()["attributes"]["data_domains"] == "FIN,QUA"

    all_tags = await wired.put(url, json={"attributes": {"data_domains": "ALL"}}, headers=headers)
    assert all_tags.status_code == 200
    assert all_tags.json()["attributes"]["data_domains"] == "ALL"

    free = await wired.put(url, json={"attributes": {"data_domains": "NOPE"}}, headers=headers)
    assert free.status_code == 200
    assert free.json()["attributes"]["data_domains"] == "NOPE"


async def test_dev_query_enforces_tag_scope(wired: AsyncClient, make_user, db_session) -> None:
    await _seed_assets(db_session)
    db_session.add(
        DataAsset(database_name="dwd", table_name="dim_untagged", comment="未打标签", tags="[]")
    )
    await db_session.commit()

    fin_dev = await make_user("dev_fin_scope", "developer")
    await _set_scope(db_session, fin_dev, "FIN")
    fin_headers = _h(create_access_token(fin_dev.id))

    allowed = await wired.post(
        "/api/dev/query", json={"sql": "SELECT * FROM ads.example_fin"}, headers=fin_headers
    )
    assert allowed.status_code == 200

    for table in ("ads.example_qua", "dwd.dim_example_date", "ads.not_registered"):
        denied = await wired.post(
            "/api/dev/query", json={"sql": f"SELECT * FROM {table}"}, headers=fin_headers
        )
        assert denied.status_code == 403, table

    # 标签在任意位置都算数：非第一个标签也能授权
    chip_dev = await make_user("dev_chip_scope", "developer")
    await _set_scope(db_session, chip_dev, "核心指标")
    chip_ok = await wired.post(
        "/api/dev/query",
        json={"sql": "SELECT * FROM ads.example_fin"},
        headers=_h(create_access_token(chip_dev.id)),
    )
    assert chip_ok.status_code == 200

    # 未设置 data_domains（缺省）/ 显式 ALL = 不限：不做任何拦截，未登记 / 未打标签的表也可访问
    default_dev = await make_user("dev_default_scope", "developer")
    default_headers = _h(create_access_token(default_dev.id))
    for table in ("ads.example_qua", "dwd.dim_untagged", "ads.not_registered"):
        opened = await wired.post(
            "/api/dev/query", json={"sql": f"SELECT * FROM {table}"}, headers=default_headers
        )
        assert opened.status_code == 200, table

    all_dev = await make_user("dev_all_scope", "developer")
    await _set_scope(db_session, all_dev, "ALL")
    all_headers = _h(create_access_token(all_dev.id))
    all_ok = await wired.post(
        "/api/dev/query", json={"sql": "SELECT * FROM ads.not_registered"}, headers=all_headers
    )
    assert all_ok.status_code == 200

    admin = await make_user("admin_scope", "admin")
    admin_headers = _h(create_access_token(admin.id))
    admin_ok = await wired.post(
        "/api/dev/query", json={"sql": "SELECT * FROM ads.not_registered"}, headers=admin_headers
    )
    assert admin_ok.status_code == 200


async def test_dev_tables_and_columns_filtered(wired: AsyncClient, make_user, db_session) -> None:
    await _seed_assets(db_session)
    fin_dev = await make_user("dev_fin_tables", "developer")
    await _set_scope(db_session, fin_dev, "FIN")
    fin_headers = _h(create_access_token(fin_dev.id))

    listed = await wired.get("/api/dev/tables", headers=fin_headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    item = listed.json()["tables"][0]
    assert item["database"] == "ads"
    assert item["table"] == "example_fin"
    assert item["tags"] == ["FIN", "核心指标"]

    denied = await wired.get("/api/dev/tables/ads.example_qua/columns", headers=fin_headers)
    assert denied.status_code == 403
    allowed = await wired.get("/api/dev/tables/ads.example_fin/columns", headers=fin_headers)
    assert allowed.status_code == 200

    admin = await make_user("admin_tables", "admin")
    everything = await wired.get("/api/dev/tables", headers=_h(create_access_token(admin.id)))
    assert everything.json()["total"] == 3


async def test_dashboard_save_checks_tag_scope(
    wired: AsyncClient, make_user, db_session
) -> None:
    await _seed_assets(db_session)
    fin_dev = await make_user("dev_dashboard", "developer")
    await _set_scope(db_session, fin_dev, "FIN")
    headers = _h(create_access_token(fin_dev.id))

    created = await wired.post(
        "/api/dashboards",
        json={
            "report_key": "example_fin_report",
            "name": "财务示例报表",
            "config": _config("ads.example_fin"),
        },
        headers=headers,
    )
    assert created.status_code == 201

    denied_create = await wired.post(
        "/api/dashboards",
        json={
            "report_key": "example_qua_report",
            "name": "质量示例报表",
            "config": _config("ads.example_qua"),
        },
        headers=headers,
    )
    assert denied_create.status_code == 400
    assert "标签" in denied_create.json()["detail"]

    denied_save = await wired.put(
        "/api/dashboards/example_fin_report",
        json={"config": _config("ads.example_qua")},
        headers=headers,
    )
    assert denied_save.status_code == 400

    admin = await make_user("admin_dashboard", "admin")
    admin_created = await wired.post(
        "/api/dashboards",
        json={
            "report_key": "example_qua_report",
            "name": "质量示例报表",
            "config": _config("ads.example_qua", name="质量示例报表"),
        },
        headers=_h(create_access_token(admin.id)),
    )
    assert admin_created.status_code == 201


async def test_no_assets_skips_checks(wired: AsyncClient, make_user) -> None:
    dev = await make_user("dev_no_assets", "developer")
    resp = await wired.post(
        "/api/dev/query",
        json={"sql": "SELECT * FROM ads.any_unregistered"},
        headers=_h(create_access_token(dev.id)),
    )
    assert resp.status_code == 200


async def test_sync_marks_missing_inactive_in_db(
    wired: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    admin = await make_user("admin_sync_db", "admin")
    headers = _h(create_access_token(admin.id))
    fake_gateway.rows = TABLE_ROWS[:1]
    await wired.post("/api/admin/data-assets/sync", headers=headers)
    asset = await db_session.scalar(select(DataAsset))
    assert asset is not None
    assert asset.active is True
    assert asset.table_name == "example_fin"
