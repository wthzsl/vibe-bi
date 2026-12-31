"""报表使用统计与访问明细：仅统计报表访问与查询，不含操作审计动作。"""

from datetime import datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models import AuditLog, Dashboard, QueryLog, ReportEvent


def _h(user) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def _seed(db: AsyncSession, admin, sample_dev, sample_viewer) -> None:
    db.add_all(
        [
            Dashboard(report_key="report_a", name="示例报表甲"),
            Dashboard(report_key="report_b", name="示例报表乙"),
        ]
    )
    events = [
        (sample_dev.id, "report_a", "portal", datetime(2026, 12, 6, 9)),
        (sample_viewer.id, "report_a", "portal", datetime(2026, 12, 6, 10)),
        (None, "report_b", "share", datetime(2026, 12, 7, 9)),
        (sample_dev.id, "report_b", "portal", datetime(2026, 12, 8, 9)),
        # 上一等长周期（11-28 ~ 12-05）
        (sample_dev.id, "report_a", "portal", datetime(2026, 12, 1, 9)),
    ]
    for user_id, report_key, source, created_at in events:
        db.add(
            ReportEvent(
                user_id=user_id,
                report_key=report_key,
                event_type="open",
                source=source,
                created_at=created_at,
            )
        )
    for user_id, report_key, created_at in [
        (sample_dev.id, "report_a", datetime(2026, 12, 6, 9)),
        (sample_viewer.id, "report_b", datetime(2026, 12, 6, 10)),
        (sample_dev.id, "report_a", datetime(2026, 12, 1, 9)),
    ]:
        db.add(
            QueryLog(
                user_id=user_id,
                report_id=report_key,
                query_id="q_u",
                sql_text="select 1",
                created_at=created_at,
            )
        )
    # 操作类审计不应出现在报表使用视图
    db.add_all(
        [
            AuditLog(
                action="dashboard.save_version",
                user_id=sample_dev.id,
                target="report_a",
                detail="version=2",
                created_at=datetime(2026, 12, 7, 9),
            ),
            AuditLog(
                action="dashboard.update_status",
                user_id=admin.id,
                target="report_a",
                detail="status=active",
                created_at=datetime(2026, 12, 7, 10),
            ),
        ]
    )
    await db.commit()


async def test_usage_overview_and_events(client: AsyncClient, make_user, db_session) -> None:
    admin = await make_user("admin_use", "admin")
    sample_dev = await make_user("sample_dev", "developer")
    sample_viewer = await make_user("sample_viewer", "viewer")
    await _seed(db_session, admin, sample_dev, sample_viewer)

    start, end = "2026-12-05T00:00:00Z", "2026-12-12T00:00:00Z"
    resp = await client.get(f"/api/admin/usage/overview?start={start}&end={end}", headers=_h(admin))
    assert resp.status_code == 200
    overview = resp.json()
    kpis = overview["kpis"]
    assert kpis["active_reports"] == {"value": 2, "previous": 1}
    assert kpis["report_opens"] == {"value": 4, "previous": 1}
    assert kpis["open_users"] == {"value": 2, "previous": 1}
    assert kpis["report_queries"] == {"value": 2, "previous": 1}
    assert overview["by_day"] == [
        {"date": "2026-12-06", "opens": 2, "queries": 2},
        {"date": "2026-12-07", "opens": 1, "queries": 0},
        {"date": "2026-12-08", "opens": 1, "queries": 0},
    ]
    reports = overview["reports"]
    assert [row["report_key"] for row in reports] == ["report_a", "report_b"]
    assert reports[0] == {
        "report_key": "report_a",
        "name": "示例报表甲",
        "opens": 2,
        "users": 2,
        "queries": 1,
    }
    assert reports[1] == {
        "report_key": "report_b",
        "name": "示例报表乙",
        "opens": 2,
        "users": 1,
        "queries": 1,
    }

    # 限定单个报表：KPI/趋势只看该报表，排行仍返回全部报表便于切换
    scoped = await client.get(
        f"/api/admin/usage/overview?start={start}&end={end}&report_key=report_a",
        headers=_h(admin),
    )
    scoped_body = scoped.json()
    assert scoped_body["kpis"]["active_reports"] == {"value": 1, "previous": 1}
    assert scoped_body["kpis"]["report_opens"] == {"value": 2, "previous": 1}
    assert scoped_body["kpis"]["open_users"] == {"value": 2, "previous": 1}
    assert scoped_body["kpis"]["report_queries"] == {"value": 1, "previous": 1}
    assert scoped_body["by_day"] == [
        {"date": "2026-12-06", "opens": 2, "queries": 1},
    ]
    assert len(scoped_body["reports"]) == 2

    no_range = await client.get("/api/admin/usage/overview", headers=_h(admin))
    assert no_range.json()["kpis"]["report_opens"] == {"value": 5, "previous": None}

    events = await client.get(f"/api/admin/usage/events?start={start}&end={end}", headers=_h(admin))
    assert events.status_code == 200
    page = events.json()
    assert page["total"] == 4
    assert [item["created_at"] for item in page["items"]] == [
        "2026-12-08T09:00:00",
        "2026-12-07T09:00:00",
        "2026-12-06T10:00:00",
        "2026-12-06T09:00:00",
    ]
    assert page["items"][1]["source"] == "share"
    assert page["items"][1]["user_id"] is None
    assert page["items"][0]["report_name"] == "示例报表乙"
    assert page["items"][2]["report_name"] == "示例报表甲"

    scoped_events = await client.get(
        f"/api/admin/usage/events?start={start}&end={end}&report_key=report_a", headers=_h(admin)
    )
    assert scoped_events.json()["total"] == 2
    assert {item["report_key"] for item in scoped_events.json()["items"]} == {"report_a"}

    paged = await client.get(
        f"/api/admin/usage/events?start={start}&end={end}&limit=1&offset=1", headers=_h(admin)
    )
    assert paged.json()["total"] == 4
    assert len(paged.json()["items"]) == 1
    assert paged.json()["items"][0]["created_at"] == "2026-12-07T09:00:00"


async def test_usage_requires_admin_and_valid_time(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin_use2", "admin")
    viewer = await make_user("sample_viewer2", "viewer")
    denied = await client.get("/api/admin/usage/overview", headers=_h(viewer))
    assert denied.status_code == 403
    denied_events = await client.get("/api/admin/usage/events", headers=_h(viewer))
    assert denied_events.status_code == 403
    bad_time = await client.get("/api/admin/usage/overview?start=not-a-time", headers=_h(admin))
    assert bad_time.status_code == 400
    bad_events_time = await client.get(
        "/api/admin/usage/events?start=not-a-time", headers=_h(admin)
    )
    assert bad_events_time.status_code == 400
