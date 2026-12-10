"""分享链接验收：免登录可看、按生成人全量权限取数、到期/下线自动失效。"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.query import get_dashboard_store
from app.core.security import create_access_token
from app.main import app
from app.models import Share, UserAttribute
from app.services.gateway import FakeGateway, get_gateway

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
    """Doris 用桩；取数读库内当前版本（去掉文件兜底桩）。"""
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    app.dependency_overrides.pop(get_dashboard_store, None)
    return client


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _online(client: AsyncClient, make_user, key: str) -> tuple[str, str]:
    """建报表 → 传 HTML 资产 → 上线，返回 (分享用登录态, report_key)。"""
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
    await client.patch(
        f"/api/dashboards/{key}/status", json={"status": "active"}, headers=_h(token)
    )
    return token, key


async def test_share_link_serves_html_without_login(wired: AsyncClient, make_user) -> None:
    token, key = await _online(wired, make_user, "share_a")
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


async def test_share_link_survives_new_version(wired: AsyncClient, make_user) -> None:
    """已上线报表保存新版本：链接不失效，始终指向当前线上版本。"""
    token, key = await _online(wired, make_user, "share_k")
    share_token = (
        await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))
    ).json()["token"]

    updated_html = HTML.replace('<div id="x">', '<div id="x" data-ver="v2">')
    saved = await wired.put(
        f"/api/dashboards/{key}/asset",
        json={"manifest": CONFIG, "html": updated_html},
        headers=_h(token),
    )
    assert saved.status_code == 200

    page = await wired.get(f"/api/shares/{share_token}")
    assert page.status_code == 200
    assert 'data-ver="v2"' in page.json()["html"]

    detail = await wired.get(f"/api/dashboards/{key}", headers=_h(token))
    assert detail.json()["status"] == "active"


async def test_share_query_uses_full_developer_permission(
    wired: AsyncClient, make_user, db_session, fake_gateway: FakeGateway
) -> None:
    token, key = await _online(wired, make_user, "share_b")
    creator = (await wired.get("/api/auth/me", headers=_h(token))).json()
    # 生成人即使被配了具体数据范围，分享链接也按开发者全量权限取数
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
    assert "1=1" in sql
    assert "dept_id IN" not in sql
    assert params == ("2026-10-01",)

    # 分享链接不能拿去查别的报表
    other = await wired.post(
        f"/api/shares/{share_token}/query",
        json={"report_id": "another", "query_id": "q_sales", "params": {}},
    )
    assert other.status_code == 403


async def test_share_requires_online_report(wired: AsyncClient, make_user) -> None:
    owner = await make_user("share_owner_c", "developer")
    token = create_access_token(owner.id)
    await wired.post(
        "/api/dashboards",
        json={"report_key": "share_c", "name": "未上线", "config": CONFIG},
        headers=_h(token),
    )
    resp = await wired.post("/api/dashboards/share_c/share", json={}, headers=_h(token))
    assert resp.status_code == 400
    assert "已下线" in resp.json()["detail"]


async def test_expired_and_archived_share_are_gone(
    wired: AsyncClient, make_user, db_session
) -> None:
    token, key = await _online(wired, make_user, "share_d")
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


async def test_share_open_counts_into_report_views(wired: AsyncClient, make_user) -> None:
    token, key = await _online(wired, make_user, "share_e")
    share_token = (
        await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))
    ).json()["token"]

    # 打开两次分享页，累计访问 +2
    assert (await wired.get(f"/api/shares/{share_token}")).status_code == 200
    assert (await wired.get(f"/api/shares/{share_token}")).status_code == 200

    current = (await wired.get(f"/api/dashboards/{key}/share", headers=_h(token))).json()
    assert current["view_count"] == 2

    # 平台内打开报表同样计一次
    assert (await wired.get(f"/api/dashboards/{key}", headers=_h(token))).status_code == 200
    current = (await wired.get(f"/api/dashboards/{key}/share", headers=_h(token))).json()
    assert current["view_count"] == 3


async def test_same_report_keeps_single_share_link(wired: AsyncClient, make_user) -> None:
    token, key = await _online(wired, make_user, "share_j")

    # 没有生成过时返回 null，前端据此显示生成表单
    assert (await wired.get(f"/api/dashboards/{key}/share", headers=_h(token))).json() is None

    first = (
        await wired.post(
            f"/api/dashboards/{key}/share", json={"expires_in_hours": 24 * 7}, headers=_h(token)
        )
    ).json()
    # 再点一次只是改有效期，不产生新链接
    second = (
        await wired.post(
            f"/api/dashboards/{key}/share", json={"expires_in_hours": 24 * 30}, headers=_h(token)
        )
    ).json()
    assert second["token"] == first["token"]
    assert second["expires_at"] > first["expires_at"]

    current = await wired.get(f"/api/dashboards/{key}/share", headers=_h(token))
    assert current.json()["token"] == first["token"]


async def test_revoke_share_invalidates_link(wired: AsyncClient, make_user) -> None:
    token, key = await _online(wired, make_user, "share_h")
    share_token = (
        await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))
    ).json()["token"]

    # 不是作者本人的开发者不能撤销
    other = await make_user("share_other", "developer")
    forbidden = await wired.delete(
        f"/api/dashboards/{key}/share", headers=_h(create_access_token(other.id))
    )
    assert forbidden.status_code == 403

    # 作者撤销后链接立即失效，弹窗回到「未生成」状态
    revoked = await wired.delete(f"/api/dashboards/{key}/share", headers=_h(token))
    assert revoked.status_code == 204
    assert (await wired.get(f"/api/shares/{share_token}")).status_code == 404
    assert (await wired.get(f"/api/dashboards/{key}/share", headers=_h(token))).json() is None
    assert (
        await wired.delete(f"/api/dashboards/{key}/share", headers=_h(token))
    ).status_code == 404


async def test_admin_can_revoke_any_share(wired: AsyncClient, make_user) -> None:
    token, key = await _online(wired, make_user, "share_i")
    share_token = (
        await wired.post(f"/api/dashboards/{key}/share", json={}, headers=_h(token))
    ).json()["token"]

    admin = await make_user("share_admin2", "admin")
    admin_token = create_access_token(admin.id)

    assert (
        await wired.delete(f"/api/dashboards/{key}/share", headers=_h(admin_token))
    ).status_code == 204
    assert (await wired.get(f"/api/shares/{share_token}")).status_code == 404
