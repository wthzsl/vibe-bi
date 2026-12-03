"""分享链接验收：免登录可看、按创建人权限取数、到期/下线自动失效。"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.query import get_dashboard_store
from app.main import app
from app.models import Share, UserAttribute
from app.services.gateway import FakeGateway, get_gateway
from app.services.whitelist import get_whitelist

WHITELIST = {"tables": {"ads.ads_sales": ["dt", "dept_id", "amt"]}}

CONFIG = {
    "name": "销售报表",
    "models": ["ads.ads_sales"],
    "queries": {
        "q_sales": {
            "sql": (
                "SELECT dept_id, SUM(amt) AS total FROM ads.ads_sales "
                "WHERE {{row_filter:dept_id}} AND dt >= {{start}} GROUP BY dept_id"
            ),
            "params": ["start"],
            "cache_ttl": 0,
        }
    },
    "row_filters": [{"field": "dept_id", "source": "user.attribute.dept_id"}],
    "export": {"enabled": True, "queries": ["q_sales"]},
}

HTML = (
    '<html><body><div id="x"></div>'
    "<script>window.vibeQuery('q_sales', {start: '2026-10-01'}).then"
    "(r => {document.getElementById('x').textContent = r.length;});</script>"
    "</body></html>"
)


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(rows=[{"dept_id": "D001", "total": 100}])


@pytest.fixture()
def wired(client: AsyncClient, fake_gateway: FakeGateway):
    """白名单与 Doris 用桩；取数读库内已发布版本（去掉文件兜底桩）。"""
    app.dependency_overrides[get_whitelist] = lambda: WHITELIST
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    app.dependency_overrides.pop(get_dashboard_store, None)
    return client


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _published(client: AsyncClient, make_user, key: str) -> tuple[str, str]:
    """建报表 → 传 HTML 资产 → 发布，返回 (分享用登录态, report_key)。"""
    from app.core.security import create_access_token

    owner = await make_user(f"{key}-author", "developer")
    token = create_access_token(owner.id)
    await client.post(
        "/api/dashboards",
        json={"report_key": key, "name": "销售报表", "config": CONFIG},
        headers=_h(token),
    )
    await client.put(
        f"/api/dashboards/{key}/asset",
        json={"manifest": CONFIG, "html": HTML},
        headers=_h(token),
    )
    await client.post(f"/api/dashboards/{key}/publish", json={}, headers=_h(token))
    return token, key


async def test_share_link_serves_html_without_login(wired: AsyncClient, make_user) -> None:
    token, key = await _published(wired, make_user, "share_a")
    created = await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))
    assert created.status_code == 200
    body = created.json()
    assert body["mode"] == "link"
    assert body["expires_at"]

    # 不带任何登录态也能拿到页面
    page = await wired.get(f"/api/shares/{body['token']}")
    assert page.status_code == 200
    assert page.json()["report_key"] == key
    assert "window.vibeQuery" in page.json()["html"]


async def test_share_query_uses_creator_row_filter(
    wired: AsyncClient, make_user, db_session, fake_gateway: FakeGateway
) -> None:
    token, key = await _published(wired, make_user, "share_b")
    creator = (await wired.get("/api/auth/me", headers=_h(token))).json()
    db_session.add(UserAttribute(user_id=creator["id"], attr_key="dept_id", attr_value="D009"))
    await db_session.commit()

    share_token = (
        await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))
    ).json()["token"]

    resp = await wired.post(
        f"/api/shares/{share_token}/query",
        json={"report_id": key, "query_id": "q_sales", "params": {"start": "2026-10-01"}},
    )
    assert resp.status_code == 200
    sql, params = fake_gateway.calls[0]
    assert "dept_id IN (%s)" in sql
    assert params == ("D009", "2026-10-01")

    # 分享链接不能拿去查别的报表
    other = await wired.post(
        f"/api/shares/{share_token}/query",
        json={"report_id": "another", "query_id": "q_sales", "params": {}},
    )
    assert other.status_code == 403


async def test_share_requires_published_report(wired: AsyncClient, make_user) -> None:
    from app.core.security import create_access_token

    owner = await make_user("share_owner_c", "developer")
    token = create_access_token(owner.id)
    await wired.post(
        "/api/dashboards",
        json={"report_key": "share_c", "name": "未发布", "config": CONFIG},
        headers=_h(token),
    )
    resp = await wired.post("/api/dashboards/share_c/share", json={}, headers=_h(token))
    assert resp.status_code == 400
    assert "尚未发布" in resp.json()["detail"]


async def test_expired_and_archived_share_are_gone(
    wired: AsyncClient, make_user, db_session
) -> None:
    token, key = await _published(wired, make_user, "share_d")
    body = (await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))).json()

    share = await db_session.scalar(select(Share).where(Share.token == body["token"]))
    share.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)
    await db_session.commit()

    expired = await wired.get(f"/api/shares/{body['token']}")
    assert expired.status_code == 410

    # 没过期的链接，报表被下线后同样失效
    fresh = (await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))).json()
    await wired.patch(
        f"/api/dashboards/{key}/status", json={"status": "offline"}, headers=_h(token)
    )
    offline = await wired.get(f"/api/shares/{fresh['token']}")
    assert offline.status_code == 404

    unknown = await wired.get("/api/shares/not-a-token")
    assert unknown.status_code == 404
