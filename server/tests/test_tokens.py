"""个人访问令牌与草稿预览票据：scope 限权、撤销即失效、票据不可当登录态。"""

import json

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.main import app
from app.services.whitelist import get_whitelist

WHITELIST = {"tables": {"ads.ads_sales": ["dt", "dept_id", "amt"]}}

INDEX_HTML = '<html><head><title>demo</title></head><body><div id="x"></div></body></html>'

SAMPLE = {"queries": {"q_sales": [{"dept_id": "D001", "amt": 100}]}}


@pytest.fixture()
def wired(client: AsyncClient, tmp_path, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path / "workspace"))
    app.dependency_overrides[get_whitelist] = lambda: WHITELIST
    yield client
    app.dependency_overrides.clear()


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _developer(client: AsyncClient, make_user, username: str, key: str) -> tuple[int, str]:
    """建一个开发者 + 一个看板，返回 (用户 id, 会话 token)。"""
    owner = await make_user(username, "developer")
    session = create_access_token(owner.id)
    resp = await client.post(
        "/api/dashboards",
        json={"report_key": key, "name": "令牌测试看板"},
        headers=_h(session),
    )
    assert resp.status_code == 201
    return owner.id, session


async def test_token_lifecycle_and_scope(wired: AsyncClient, make_user) -> None:
    _, session = await _developer(wired, make_user, "tok_author", "tok_demo")

    created = await wired.post(
        "/api/tokens",
        json={"name": "qoder", "scopes": ["workspace:read", "workspace:write"], "expires_days": 30},
        headers=_h(session),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    plain = body["token"]
    assert plain.startswith("vbt_")
    assert body["status"] == "active"
    assert body["mcp_env"]["VIBE_TOKEN"] == plain

    # 明文只在创建时出现：列表里只能看到前缀
    listed = await wired.get("/api/tokens", headers=_h(session))
    assert listed.status_code == 200
    item = listed.json()[0]
    assert "token" not in item
    assert item["display_prefix"] == plain[:12]

    # 令牌可读工作区
    ws = await wired.get("/api/workspace", headers=_h(plain))
    assert ws.status_code == 200

    # 但没给 report:publish，发布被拒
    publish = await wired.post("/api/dashboards/tok_demo/publish", json={}, headers=_h(plain))
    assert publish.status_code == 403
    assert "report:publish" in publish.json()["detail"]

    # 令牌不能管理令牌（防提权）
    forbidden = await wired.get("/api/tokens", headers=_h(plain))
    assert forbidden.status_code == 403

    # 撤销后立刻失效
    revoked = await wired.delete(f"/api/tokens/{body['id']}", headers=_h(session))
    assert revoked.status_code == 200
    after = await wired.get("/api/workspace", headers=_h(plain))
    assert after.status_code == 401


async def test_token_unknown_scope_rejected(wired: AsyncClient, make_user) -> None:
    _, session = await _developer(wired, make_user, "tok_bad", "tok_bad_demo")
    resp = await wired.post(
        "/api/tokens",
        json={"name": "bad", "scopes": ["admin:everything"]},
        headers=_h(session),
    )
    assert resp.status_code == 400


async def test_preview_ticket_flow(wired: AsyncClient, make_user) -> None:
    _, session = await _developer(wired, make_user, "prev_author", "prev_demo")
    headers = _h(session)

    for name, content in (
        ("asset.json", json.dumps({"id": "prev_demo", "name": "预览", "entry": "index.html"})),
        ("index.html", INDEX_HTML),
        ("sample_data.json", json.dumps(SAMPLE)),
    ):
        resp = await wired.put(
            f"/api/workspace/prev_demo/files/{name}", json={"content": content}, headers=headers
        )
        assert resp.status_code == 200, resp.text

    ticket_resp = await wired.post("/api/workspace/prev_demo/preview-ticket", headers=headers)
    assert ticket_resp.status_code == 200, ticket_resp.text
    ticket_body = ticket_resp.json()
    assert ticket_body["expires_in"] == 300
    assert "ticket=" in ticket_body["url"]
    # URL 里不能出现登录态 JWT
    assert session not in ticket_body["url"]

    path = ticket_body["url"].split("http://test", 1)[-1]
    page = await wired.get(path)
    assert page.status_code == 200
    assert "window.__VIBE_SAMPLE__" in page.text
    assert "q_sales" in page.text

    # 票据不属于会话凭证，不能拿去调其它接口
    me = await wired.get("/api/auth/me", headers=_h(ticket_body["ticket"]))
    assert me.status_code == 401


async def test_preview_ticket_bound_to_report(wired: AsyncClient, make_user) -> None:
    _, session = await _developer(wired, make_user, "prev_author2", "prev_a")
    session2 = await _developer(wired, make_user, "prev_author3", "prev_b")
    headers = _h(session2[1])

    await wired.put(
        "/api/workspace/prev_b/files/index.html",
        json={"content": INDEX_HTML},
        headers=headers,
    )
    ticket = (await wired.post("/api/workspace/prev_b/preview-ticket", headers=headers)).json()[
        "ticket"
    ]

    # 票据绑定 prev_b，换到别的报表无效
    resp = await wired.get(f"/api/workspace/prev_a/preview?ticket={ticket}")
    assert resp.status_code == 401
