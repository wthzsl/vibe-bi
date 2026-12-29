"""性能管理：全局默认查询超时、报表单独超时、查询链路生效。"""

import json
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.query import get_dashboard_store
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models import AuditLog, Dashboard
from app.services import performance
from app.services.dashboard_store import FileDashboardStore
from app.services.gateway import FakeGateway, get_gateway

DASHBOARD = {
    "id": "sales",
    "name": "示例报表",
    "queries": {
        "q_now": {
            "sql": "SELECT dept_id FROM ads.example_sales",
            "params": [],
            "cache_ttl": 0,
        }
    },
}


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _admin_headers(make_user, name: str = "admin_perf") -> dict:
    admin = await make_user(name, "admin")
    return _h(create_access_token(admin.id))


# ---------- 纯逻辑：默认值回退 / 报表覆盖 ----------


async def test_default_timeout_comes_from_settings_when_unset(db_session) -> None:
    settings = get_settings()
    assert settings.query_timeout_seconds == 60
    assert await performance.get_default_query_timeout(db_session) == 60

    await performance.set_default_query_timeout(db_session, 90)
    await db_session.commit()
    assert await performance.get_default_query_timeout(db_session) == 90

    await performance.set_default_query_timeout(db_session, 45)
    await db_session.commit()
    assert await performance.get_default_query_timeout(db_session) == 45


async def test_effective_timeout_prefers_report_override(db_session) -> None:
    db_session.add(Dashboard(report_key="sample_report", name="示例报表"))
    await db_session.commit()

    assert await performance.get_report_query_timeout(db_session, "sample_report") is None
    assert await performance.effective_query_timeout(db_session, "sample_report") == 60

    await performance.set_default_query_timeout(db_session, 75)
    await db_session.commit()
    assert await performance.effective_query_timeout(db_session, "sample_report") == 75

    row = await db_session.scalar(select(Dashboard).where(Dashboard.report_key == "sample_report"))
    row.query_timeout_seconds = 180
    await db_session.commit()
    assert await performance.get_report_query_timeout(db_session, "sample_report") == 180
    assert await performance.effective_query_timeout(db_session, "sample_report") == 180

    # 无报表记录（如文件回退模式的草稿）按全局默认处理
    assert await performance.effective_query_timeout(db_session, "missing_report") == 75


# ---------- 管理 API ----------


async def test_performance_admin_permissions_and_overview(
    client: AsyncClient, make_user, db_session
) -> None:
    dev = await make_user("dev_perf", "developer")
    dev_h = _h(create_access_token(dev.id))
    assert (await client.get("/api/admin/performance", headers=dev_h)).status_code == 403
    assert (
        await client.put(
            "/api/admin/performance/default",
            json={"query_timeout_seconds": 10},
            headers=dev_h,
        )
    ).status_code == 403
    assert (
        await client.put(
            "/api/admin/performance/reports/sales",
            json={"query_timeout_seconds": 10},
            headers=dev_h,
        )
    ).status_code == 403

    db_session.add_all(
        [
            Dashboard(report_key="sales", name="示例报表", status="active"),
            Dashboard(
                report_key="old_report",
                name="已归档示例",
                status="archived",
                query_timeout_seconds=30,
            ),
        ]
    )
    await db_session.commit()

    admin_h = await _admin_headers(make_user)
    resp = await client.get("/api/admin/performance", headers=admin_h)
    assert resp.status_code == 200
    body = resp.json()
    assert body["default_query_timeout_seconds"] == 60
    assert body["min_query_timeout_seconds"] == 1
    assert body["max_query_timeout_seconds"] == 3600
    assert [item["report_key"] for item in body["reports"]] == ["sales"]
    assert body["reports"][0]["query_timeout_seconds"] is None


async def test_performance_update_default_and_report_timeout(
    client: AsyncClient, make_user, db_session
) -> None:
    admin_h = await _admin_headers(make_user)
    db_session.add(Dashboard(report_key="sales", name="示例报表", status="active"))
    await db_session.commit()

    for bad in (0, 3601):
        resp = await client.put(
            "/api/admin/performance/default",
            json={"query_timeout_seconds": bad},
            headers=admin_h,
        )
        assert resp.status_code == 422

    updated = await client.put(
        "/api/admin/performance/default",
        json={"query_timeout_seconds": 120},
        headers=admin_h,
    )
    assert updated.status_code == 200
    assert updated.json() == {"default_query_timeout_seconds": 120}

    overview = (await client.get("/api/admin/performance", headers=admin_h)).json()
    assert overview["default_query_timeout_seconds"] == 120

    set_resp = await client.put(
        "/api/admin/performance/reports/sales",
        json={"query_timeout_seconds": 600},
        headers=admin_h,
    )
    assert set_resp.status_code == 200
    assert set_resp.json() == {
        "report_key": "sales",
        "name": "示例报表",
        "status": "active",
        "query_timeout_seconds": 600,
    }

    for bad in (0, 3601):
        resp = await client.put(
            "/api/admin/performance/reports/sales",
            json={"query_timeout_seconds": bad},
            headers=admin_h,
        )
        assert resp.status_code == 422

    missing = await client.put(
        "/api/admin/performance/reports/nope",
        json={"query_timeout_seconds": 30},
        headers=admin_h,
    )
    assert missing.status_code == 404

    cleared = await client.put(
        "/api/admin/performance/reports/sales",
        json={"query_timeout_seconds": None},
        headers=admin_h,
    )
    assert cleared.status_code == 200
    assert cleared.json()["query_timeout_seconds"] is None
    row = await db_session.scalar(select(Dashboard).where(Dashboard.report_key == "sales"))
    await db_session.refresh(row)
    assert row.query_timeout_seconds is None

    actions = (
        await db_session.scalars(
            select(AuditLog.action).where(AuditLog.action.like("performance.%"))
        )
    ).all()
    assert sorted(actions) == [
        "performance.update_default",
        "performance.update_report_timeout",
        "performance.update_report_timeout",
    ]


# ---------- 查询链路：按报表超时传给执行器 ----------


@pytest.fixture()
def reports_root(tmp_path: Path) -> Path:
    report_dir = tmp_path / "sales"
    report_dir.mkdir()
    (report_dir / "dashboard.json").write_text(
        json.dumps(DASHBOARD, ensure_ascii=False), encoding="utf-8"
    )
    return tmp_path


async def test_query_uses_report_timeout_override(
    client: AsyncClient, make_user, db_session, reports_root: Path
) -> None:
    db_session.add(
        Dashboard(
            report_key="sales",
            name="示例报表",
            status="active",
            visibility_scope="all",
            current_version_id=1,
        )
    )
    await db_session.commit()

    gateway = FakeGateway(rows=[{"dept_id": "D001"}])
    app.dependency_overrides[get_dashboard_store] = lambda: FileDashboardStore(reports_root)
    app.dependency_overrides[get_gateway] = lambda: gateway

    viewer = await make_user("viewer_perf", "viewer")
    headers = _h(create_access_token(viewer.id))
    payload = {"report_id": "sales", "query_id": "q_now", "params": {}}

    first = await client.post("/api/query", json=payload, headers=headers)
    assert first.status_code == 200
    assert gateway.timeouts == [60]

    admin_h = await _admin_headers(make_user)
    await client.put(
        "/api/admin/performance/reports/sales",
        json={"query_timeout_seconds": 180},
        headers=admin_h,
    )
    second = await client.post("/api/query", json=payload, headers=headers)
    assert second.status_code == 200
    assert gateway.timeouts == [60, 180]

    await client.put(
        "/api/admin/performance/reports/sales",
        json={"query_timeout_seconds": None},
        headers=admin_h,
    )
    await client.put(
        "/api/admin/performance/default",
        json={"query_timeout_seconds": 75},
        headers=admin_h,
    )
    third = await client.post("/api/query", json=payload, headers=headers)
    assert third.status_code == 200
    assert gateway.timeouts == [60, 180, 75]
