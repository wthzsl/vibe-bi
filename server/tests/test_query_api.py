"""M3 验收：查询 API 全链路（登录→校验→行级过滤→缓存→审计）。"""

import json
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.query import get_dashboard_store
from app.core.security import create_access_token
from app.main import app
from app.models import QueryLog, UserAttribute
from app.services.dashboard_store import FileDashboardStore
from app.services.gateway import FakeGateway, get_gateway

DASHBOARD = {
    "id": "sales",
    "name": "销售报表",
    "queries": {
        "q_sales": {
            "sql": (
                "SELECT dept_id, SUM(amt) AS total FROM ads.ads_sales "
                "WHERE {{row_filter:dept_id}} AND dt >= {{start}} GROUP BY dept_id"
            ),
            "params": ["start"],
            "cache_ttl": 60,
        },
        "q_bad": {"sql": "DELETE FROM ads.ads_sales", "params": [], "cache_ttl": 0},
        "q_no_cache": {
            "sql": "SELECT dept_id FROM ads.ads_sales WHERE {{row_filter:dept_id}}",
            "params": [],
            "cache_ttl": 0,
        },
    },
    "row_filters": [{"field": "dept_id", "source": "user.attribute.dept_id"}],
}


@pytest.fixture()
def reports_root(tmp_path: Path) -> Path:
    report_dir = tmp_path / "sales"
    report_dir.mkdir()
    (report_dir / "dashboard.json").write_text(
        json.dumps(DASHBOARD, ensure_ascii=False), encoding="utf-8"
    )
    return tmp_path


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(rows=[{"dept_id": "D001", "total": 100}])


@pytest.fixture()
def wired_client(client: AsyncClient, reports_root: Path, fake_gateway: FakeGateway):
    app.dependency_overrides[get_dashboard_store] = lambda: FileDashboardStore(reports_root)
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    return client


async def _set_attr(db_session, user, key: str, value: str) -> None:
    db_session.add(UserAttribute(user_id=user.id, attr_key=key, attr_value=value))
    await db_session.commit()


async def test_query_success_with_row_filter(
    wired_client: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    user = await make_user("analyst", "viewer")
    await _set_attr(db_session, user, "dept_id", "D001")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}

    resp = await wired_client.post(
        "/api/query",
        json={"report_id": "sales", "query_id": "q_sales", "params": {"start": "2026-10-01"}},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["rows"] == [{"dept_id": "D001", "total": 100}]
    assert body["cache_hit"] is False

    sql, params = fake_gateway.calls[0]
    assert "dept_id IN (%s)" in sql
    assert params == ("D001", "2026-10-01")


async def test_row_filter_can_use_profile_name(
    wired_client: AsyncClient, fake_gateway: FakeGateway, make_user, reports_root: Path
) -> None:
    """姓名/部门不算 user_attributes 行，也应按属性参与行级过滤。"""
    path = reports_root / "sales" / "dashboard.json"
    dashboard = json.loads(path.read_text(encoding="utf-8"))
    dashboard["queries"]["q_emp"] = {
        "sql": "SELECT emp_no FROM ads.ads_sales WHERE {{row_filter:emp_no}}",
        "params": [],
        "cache_ttl": 0,
    }
    dashboard["row_filters"] = [{"field": "emp_no", "source": "user.attribute.name"}]
    path.write_text(json.dumps(dashboard, ensure_ascii=False), encoding="utf-8")

    user = await make_user("analyst_name", "viewer")
    resp = await wired_client.post(
        "/api/query",
        json={"report_id": "sales", "query_id": "q_emp", "params": {}},
        headers={"Authorization": f"Bearer {create_access_token(user.id)}"},
    )
    assert resp.status_code == 200
    sql, params = fake_gateway.calls[0]
    assert "emp_no IN (%s)" in sql
    assert params == ("analyst_name",)


async def test_cache_hit_on_second_call(
    wired_client: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    user = await make_user("analyst2", "viewer")
    await _set_attr(db_session, user, "dept_id", "D002")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    payload = {"report_id": "sales", "query_id": "q_sales", "params": {"start": "2026-10-02"}}

    first = await wired_client.post("/api/query", json=payload, headers=headers)
    second = await wired_client.post("/api/query", json=payload, headers=headers)

    assert first.json()["cache_hit"] is False
    assert second.json()["cache_hit"] is True
    assert len(fake_gateway.calls) == 1


async def test_unauthenticated_401(wired_client: AsyncClient) -> None:
    resp = await wired_client.post(
        "/api/query", json={"report_id": "sales", "query_id": "q_sales", "params": {"start": "x"}}
    )
    assert resp.status_code == 401


async def test_report_not_found_404(wired_client: AsyncClient, make_user, db_session) -> None:
    user = await make_user("u404", "viewer")
    await _set_attr(db_session, user, "dept_id", "D001")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    resp = await wired_client.post(
        "/api/query", json={"report_id": "nope", "query_id": "q", "params": {}}, headers=headers
    )
    assert resp.status_code == 404


async def test_query_not_found_404(wired_client: AsyncClient, make_user, db_session) -> None:
    user = await make_user("u405", "viewer")
    await _set_attr(db_session, user, "dept_id", "D001")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    resp = await wired_client.post(
        "/api/query", json={"report_id": "sales", "query_id": "nope", "params": {}}, headers=headers
    )
    assert resp.status_code == 404


async def test_blocked_keyword_400(wired_client: AsyncClient, make_user, db_session) -> None:
    user = await make_user("u400", "viewer")
    await _set_attr(db_session, user, "dept_id", "D001")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    resp = await wired_client.post(
        "/api/query",
        json={"report_id": "sales", "query_id": "q_bad", "params": {}},
        headers=headers,
    )
    assert resp.status_code == 400
    assert "关键字" in resp.json()["detail"]


async def test_missing_attr_treated_as_all(
    wired_client: AsyncClient, fake_gateway: FakeGateway, make_user
) -> None:
    user = await make_user("no_attr", "viewer")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    # 参数与其它用例错开，避免命中同一份查询缓存
    resp = await wired_client.post(
        "/api/query",
        json={"report_id": "sales", "query_id": "q_sales", "params": {"start": "2026-12-01"}},
        headers=headers,
    )
    assert resp.status_code == 200
    assert "1=1" in fake_gateway.calls[0][0]


async def test_all_attr_exempt(
    wired_client: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    user = await make_user("boss_user", "viewer")
    await _set_attr(db_session, user, "dept_id", "ALL")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    resp = await wired_client.post(
        "/api/query",
        json={"report_id": "sales", "query_id": "q_sales", "params": {"start": "2026-10-01"}},
        headers=headers,
    )
    assert resp.status_code == 200
    assert "1=1" in fake_gateway.calls[0][0]


async def test_query_log_written(wired_client: AsyncClient, make_user, db_session) -> None:
    user = await make_user("audit_user", "viewer")
    await _set_attr(db_session, user, "dept_id", "D009")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    await wired_client.post(
        "/api/query",
        json={"report_id": "sales", "query_id": "q_sales", "params": {"start": "2026-10-03"}},
        headers=headers,
    )
    logs = (await db_session.scalars(select(QueryLog))).all()
    assert len(logs) == 1
    assert logs[0].report_id == "sales"
    assert logs[0].user_id == user.id


async def test_request_body_with_sql_rejected(
    wired_client: AsyncClient, make_user, db_session
) -> None:
    """浏览器永不提交 SQL：请求体多带 sql 字段被 4xx 拒绝（验收 #3）。"""
    user = await make_user("sqlinject", "viewer")
    await _set_attr(db_session, user, "dept_id", "D001")
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    resp = await wired_client.post(
        "/api/query",
        json={
            "report_id": "sales",
            "query_id": "q_sales",
            "params": {"start": "x"},
            "sql": "DROP TABLE ads.ads_sales",
        },
        headers=headers,
    )
    assert resp.status_code in (400, 422)
