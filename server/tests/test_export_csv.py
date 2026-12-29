"""CSV 导出验收：走行级权限链路 + 列名映射 + BOM（v3 §3.3 仅 CSV）。"""

import json
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.query import get_dashboard_store
from app.core.security import create_access_token
from app.main import app
from app.models import UserAttribute
from app.services.dashboard_store import FileDashboardStore
from app.services.gateway import FakeGateway, get_gateway

DASHBOARD = {
    "id": "sales",
    "name": "销售报表",
    "models": ["ads.ads_sales"],
    "queries": {
        "q_sales": {
            "sql": "SELECT dept_id, SUM(amt) AS total FROM ads.ads_sales WHERE {{row_filter:dept_id}}",
            "params": [],
            "cache_ttl": 0,
        },
        "q_hidden": {
            "sql": "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}}",
            "params": [],
            "cache_ttl": 0,
        },
    },
    "row_filters": [{"field": "dept_id", "source": "user.attribute.dept_id"}],
    "export": {
        "enabled": True,
        "queries": ["q_sales"],
        "column_labels": {"dept_id": "部门", "total": "销售额"},
    },
}

DASHBOARD_NO_EXPORT = {**DASHBOARD, "export": {"enabled": False, "queries": []}}


@pytest.fixture()
def _wire(tmp_path: Path):
    report_dir = tmp_path / "sales"
    report_dir.mkdir()
    (report_dir / "asset.json").write_text(
        json.dumps(DASHBOARD, ensure_ascii=False), encoding="utf-8"
    )

    noexp_dir = tmp_path / "noexp"
    noexp_dir.mkdir()
    (noexp_dir / "asset.json").write_text(
        json.dumps(DASHBOARD_NO_EXPORT, ensure_ascii=False), encoding="utf-8"
    )
    return tmp_path


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(rows=[{"dept_id": "D001", "total": 100}])


@pytest.fixture()
def wired(client: AsyncClient, _wire: Path, fake_gateway: FakeGateway):
    app.dependency_overrides[get_dashboard_store] = lambda: FileDashboardStore(_wire)
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    return client


async def _user_with_dept(make_user, db_session, name: str, dept: str) -> str:
    user = await make_user(name, "viewer")
    db_session.add(UserAttribute(user_id=user.id, attr_key="dept_id", attr_value=dept))
    await db_session.commit()
    return create_access_token(user.id)


async def test_export_csv_applies_row_filter_and_labels(
    wired: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    token = await _user_with_dept(make_user, db_session, "exp_user", "D001")
    resp = await wired.post(
        "/api/query/export/csv",
        json={"report_id": "sales", "query_id": "q_sales", "params": {}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]

    sql, params = fake_gateway.calls[0]
    assert "dept_id IN (%s)" in sql
    assert params == ("D001",)

    text = resp.content.decode("utf-8")
    assert text.startswith("\ufeff")
    lines = text.lstrip("\ufeff").splitlines()
    assert lines[0] == "部门,销售额"
    assert lines[1] == "D001,100"
    assert fake_gateway.stream_timeouts == [300]


async def test_export_timeout_follows_report_timeout(
    wired: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    from app.models import Dashboard

    user = await make_user("exp_user_slow", "viewer")
    db_session.add(UserAttribute(user_id=user.id, attr_key="dept_id", attr_value="D009"))
    db_session.add(
        Dashboard(
            report_key="sales",
            name="销售报表",
            owner_id=user.id,
            query_timeout_seconds=1200,
        )
    )
    await db_session.commit()
    token = create_access_token(user.id)
    resp = await wired.post(
        "/api/query/export/csv",
        json={"report_id": "sales", "query_id": "q_sales", "params": {}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert fake_gateway.stream_timeouts == [1200]


async def test_export_csv_query_not_in_scope_403(wired: AsyncClient, make_user, db_session) -> None:
    token = await _user_with_dept(make_user, db_session, "exp_user2", "D002")
    resp = await wired.post(
        "/api/query/export/csv",
        json={"report_id": "sales", "query_id": "q_hidden", "params": {}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


async def test_export_csv_disabled_403(wired: AsyncClient, make_user, db_session) -> None:
    token = await _user_with_dept(make_user, db_session, "exp_user3", "D003")
    resp = await wired.post(
        "/api/query/export/csv",
        json={"report_id": "noexp", "query_id": "q_sales", "params": {}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


async def test_export_csv_unauthenticated_401(wired: AsyncClient) -> None:
    resp = await wired.post(
        "/api/query/export/csv",
        json={"report_id": "sales", "query_id": "q_sales", "params": {}},
    )
    assert resp.status_code == 401
