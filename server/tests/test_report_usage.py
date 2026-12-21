"""报表使用记录：门户打开与分享页打开各记一条事件，失败访问不记。"""

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models import ReportEvent

CONFIG = {
    "name": "销售报表",
    "models": ["ads.ads_sales"],
    "queries": {"q_sales": {"sql": "SELECT dept_id FROM ads.ads_sales", "params": []}},
}

HTML = "<html><body><div id='x'>ok</div></body></html>"


def _h(user) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def _online(client: AsyncClient, owner, key: str) -> None:
    created = await client.post(
        "/api/dashboards",
        json={"report_key": key, "name": "销售报表", "config": CONFIG},
        headers=_h(owner),
    )
    assert created.status_code == 201
    uploaded = await client.put(
        f"/api/dashboards/{key}/asset",
        json={"manifest": CONFIG, "html": HTML},
        headers=_h(owner),
    )
    assert uploaded.status_code == 200
    await client.patch(
        f"/api/dashboards/{key}/status", json={"status": "active"}, headers=_h(owner)
    )
    granted = await client.put(
        f"/api/dashboards/{key}/visibility",
        json={"scope": "all", "targets": []},
        headers=_h(owner),
    )
    assert granted.status_code == 200


async def _events(db: AsyncSession, report_key: str) -> list[ReportEvent]:
    rows = await db.scalars(
        select(ReportEvent).where(ReportEvent.report_key == report_key).order_by(ReportEvent.id)
    )
    return list(rows.all())


async def test_portal_open_records_event(client: AsyncClient, make_user, db_session) -> None:
    owner = await make_user("author_usage", "developer")
    viewer = await make_user("viewer_usage", "viewer")
    await _online(client, owner, "usage_a")

    first = await client.get("/api/dashboards/usage_a/asset", headers=_h(viewer))
    assert first.status_code == 200
    second = await client.get("/api/dashboards/usage_a/asset", headers=_h(viewer))
    assert second.status_code == 200

    events = await _events(db_session, "usage_a")
    assert len(events) == 2
    assert all(
        event.user_id == viewer.id and event.event_type == "open" and event.source == "portal"
        for event in events
    )


async def test_failed_open_records_nothing(client: AsyncClient, make_user, db_session) -> None:
    owner = await make_user("author_usage2", "developer")
    viewer = await make_user("viewer_usage2", "viewer")
    await _online(client, owner, "usage_b")
    await client.patch(
        "/api/dashboards/usage_b/status", json={"status": "offline"}, headers=_h(owner)
    )

    denied = await client.get("/api/dashboards/usage_b/asset", headers=_h(viewer))
    assert denied.status_code == 403
    assert await _events(db_session, "usage_b") == []


async def test_share_open_records_event_without_user(
    client: AsyncClient, make_user, db_session
) -> None:
    owner = await make_user("author_usage3", "developer")
    await _online(client, owner, "usage_c")
    created = await client.post("/api/dashboards/usage_c/share", json={}, headers=_h(owner))
    assert created.status_code == 200
    share_token = created.json()["token"]

    opened = await client.get(f"/api/shares/{share_token}")
    assert opened.status_code == 200

    events = await _events(db_session, "usage_c")
    assert len(events) == 1
    assert events[0].user_id is None
    assert events[0].event_type == "open"
    assert events[0].source == "share"
