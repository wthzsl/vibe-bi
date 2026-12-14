"""SSO 登录：登录方式目录、state 校验、企微身份落库与角色映射。"""

from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.core.identity import wecom as wecom_module
from app.core.identity.wecom import WeComProvider
from app.core.security import create_access_token
from app.models import Department, User, UserAttribute

AUTH_BASE = {
    "auth_providers": "local,wecom",
    "wecom_corp_id": "ww-test",
    "wecom_agent_id": "1000002",
    "wecom_secret": "test-secret",
    "wecom_redirect_uri": "https://bi.example.com/api/auth/oauth/wecom/callback",
    "frontend_base_url": "https://bi.example.com",
    "sso_jit": True,
    "sso_default_role": "viewer",
    "sso_role_map": "",
    "jwt_secret": "test-secret-0123456789abcdef0123456789abcdef",
}


@pytest.fixture()
def sso_settings(monkeypatch):
    def _apply(**overrides):
        values = {**AUTH_BASE, **overrides}
        settings = Settings(_env_file=None, **values)
        monkeypatch.setattr("app.api.auth.get_settings", lambda: settings)
        monkeypatch.setattr("app.api.sso_diag.get_settings", lambda: settings)
        wecom_module._token_cache.clear()
        wecom_module._dept_cache.clear()
        return settings

    return _apply


@pytest.fixture()
def fake_wecom(monkeypatch):
    """替换企微 HTTP 出口：返回固定的 userid / 姓名 / 部门。"""
    state = {
        "userid": "EMP100",
        "name": "示例用户",
        "department": [2],
        "alias": "",
        "email": "sample.user@example.com",
        "extattr": {"attrs": []},
    }

    async def fake_get_json(self, path, params, *, with_token):
        if path == "/cgi-bin/gettoken":
            return {"errcode": 0, "access_token": "tk", "expires_in": 7200}
        if path == "/cgi-bin/auth/getuserinfo":
            return {"errcode": 0, "userid": state["userid"]}
        if path == "/cgi-bin/user/get":
            return {
                "errcode": 0,
                "name": state["name"],
                "alias": state["alias"],
                "email": state["email"],
                "department": state["department"],
                "extattr": state["extattr"],
            }
        if path == "/cgi-bin/department/list":
            return {"errcode": 0, "department": [{"id": 2, "name": "示例部门"}]}
        raise AssertionError(f"未预期的企微接口: {path}")

    monkeypatch.setattr(WeComProvider, "_get_json", fake_get_json)
    return state


async def _state(client: AsyncClient) -> str:
    resp = await client.get("/api/auth/oauth/wecom/authorize")
    assert resp.status_code == 200
    query = parse_qs(urlparse(resp.json()["authorize_url"]).query)
    return query["state"][0]


async def _callback(client: AsyncClient, state: str):
    return await client.get(
        f"/api/auth/oauth/wecom/callback?code=fake-code&state={state}",
        follow_redirects=False,
    )


def _token_from(location: str) -> str:
    return location.split("#token=", 1)[1]


async def test_providers_lists_configured(client: AsyncClient, sso_settings) -> None:
    sso_settings()
    resp = await client.get("/api/auth/providers")
    assert resp.status_code == 200
    assert [item["code"] for item in resp.json()] == ["local", "wecom"]


async def test_providers_hides_unconfigured_wecom(client: AsyncClient, sso_settings) -> None:
    sso_settings(wecom_corp_id="")
    codes = [item["code"] for item in (await client.get("/api/auth/providers")).json()]
    assert codes == ["local"]


async def test_authorize_rejects_disabled_provider(client: AsyncClient, sso_settings) -> None:
    sso_settings(wecom_corp_id="")
    resp = await client.get("/api/auth/oauth/wecom/authorize")
    assert resp.status_code == 404


async def test_local_login_disabled(client: AsyncClient, sso_settings) -> None:
    sso_settings(auth_providers="wecom")
    resp = await client.post(
        "/api/auth/login", json={"employee_id": "EMP100", "password": "whatever"}
    )
    assert resp.status_code == 403


async def test_wecom_jit_provisions_viewer(
    client: AsyncClient, sso_settings, fake_wecom, db_session
) -> None:
    sso_settings()
    state = await _state(client)
    resp = await _callback(client, state)
    assert resp.status_code == 307
    token = _token_from(resp.headers["location"])

    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    body = me.json()
    assert body["name"] == "示例用户"
    assert body["department"] == "示例部门"
    assert body["roles"] == ["viewer"]
    assert body["attributes"]["employee_id"] == "EMP100"
    # 部门字典里没有对应部门时不写 org_code，不默认给全量
    assert "org_code" not in body["attributes"]

    user = await db_session.scalar(select(User).where(User.external_id == "wecom:EMP100"))
    assert user is not None
    assert user.auth_provider == "wecom"


async def test_wecom_maps_department_to_org_code(
    client: AsyncClient, sso_settings, fake_wecom, db_session
) -> None:
    sso_settings()
    db_session.add(Department(code="D001", name="示例部门"))
    await db_session.commit()

    state = await _state(client)
    resp = await _callback(client, state)
    token = _token_from(resp.headers["location"])
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["attributes"]["org_code"] == "D001"


async def test_wecom_matches_by_alias_when_userid_differs(
    client: AsyncClient, sso_settings, fake_wecom, make_user, db_session
) -> None:
    sso_settings()
    fake_wecom["userid"] = "wx_abc"
    fake_wecom["alias"] = "EMP300"
    user = await make_user("EMP300", "viewer", password="pw123456")
    db_session.add(UserAttribute(user_id=user.id, attr_key="employee_id", attr_value="EMP300"))
    await db_session.commit()

    state = await _state(client)
    resp = await _callback(client, state)
    token = _token_from(resp.headers["location"])
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["id"] == user.id


async def test_wecom_matches_precreated_user_by_employee_id(
    client: AsyncClient, sso_settings, fake_wecom, make_user, db_session
) -> None:
    sso_settings()
    fake_wecom["userid"] = "EMP200"
    user = await make_user("EMP200", "developer", password="pw123456")
    db_session.add(UserAttribute(user_id=user.id, attr_key="employee_id", attr_value="EMP200"))
    await db_session.commit()

    state = await _state(client)
    resp = await _callback(client, state)
    token = _token_from(resp.headers["location"])
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    body = me.json()
    assert body["id"] == user.id
    # 角色归平台管理：沿用原 developer，不被默认 viewer 覆盖
    assert body["roles"] == ["developer"]


async def test_wecom_refreshes_existing_user_profile(
    client: AsyncClient, sso_settings, fake_wecom, make_user, db_session
) -> None:
    sso_settings()
    user = await make_user("EMP200", "developer", password="pw123456")
    db_session.add(UserAttribute(user_id=user.id, attr_key="employee_id", attr_value="EMP200"))
    await db_session.commit()

    # 企微侧改名、部门同步过来；管理员设置的工号不被覆盖
    fake_wecom["userid"] = "EMP200"
    fake_wecom["name"] = "新姓名"
    state = await _state(client)
    resp = await _callback(client, state)
    token = _token_from(resp.headers["location"])
    body = (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})).json()

    assert body["id"] == user.id
    assert body["name"] == "新姓名"
    assert body["department"] == "示例部门"
    assert body["attributes"]["email"] == "sample.user@example.com"
    assert body["attributes"]["employee_id"] == "EMP200"


async def test_wecom_role_map_applied_on_create(
    client: AsyncClient, sso_settings, fake_wecom
) -> None:
    sso_settings(sso_role_map='{"示例部门": "developer"}')
    state = await _state(client)
    resp = await _callback(client, state)
    token = _token_from(resp.headers["location"])
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["roles"] == ["developer"]


async def test_wecom_department_falls_back_to_extattr(
    client: AsyncClient, sso_settings, fake_wecom, make_user, db_session
) -> None:
    """应用没有通讯录权限时 department 为空，用自定义属性 Dept 兜底。"""
    sso_settings()
    user = await make_user("EMP200", "developer", password="pw123456")
    db_session.add(UserAttribute(user_id=user.id, attr_key="employee_id", attr_value="EMP200"))
    await db_session.commit()

    fake_wecom["userid"] = "EMP200"
    fake_wecom["department"] = []
    fake_wecom["extattr"] = {
        "attrs": [{"name": "Dept", "value": "示例部门", "text": {"value": "示例部门"}}]
    }

    state = await _state(client)
    resp = await _callback(client, state)
    token = _token_from(resp.headers["location"])
    body = (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
    assert body["department"] == "示例部门"


async def test_wecom_jit_disabled_rejects(
    client: AsyncClient, sso_settings, fake_wecom, db_session
) -> None:
    sso_settings(sso_jit=False)
    state = await _state(client)
    resp = await _callback(client, state)
    assert resp.status_code == 307
    error = parse_qs(urlparse(resp.headers["location"]).query)["error"][0]
    assert "未开通" in error
    assert await db_session.scalar(select(User).where(User.external_id == "wecom:EMP100")) is None


async def test_callback_rejects_bad_state(client: AsyncClient, sso_settings, fake_wecom) -> None:
    sso_settings()
    resp = await client.get(
        "/api/auth/oauth/wecom/callback?code=fake-code&state=forged",
        follow_redirects=False,
    )
    assert resp.status_code == 307
    assert "#token=" not in resp.headers["location"]


async def test_qr_authorize_url_encodes_redirect_uri_once(sso_settings) -> None:
    settings = sso_settings(wecom_login_mode="qr")
    url = await WeComProvider(settings).authorize_url("st")
    query = parse_qs(urlparse(url).query)
    assert query["login_type"] == ["CorpApp"]
    assert query["agentid"] == ["1000002"]
    assert query["redirect_uri"] == [settings.wecom_redirect_uri]
    assert query["state"] == ["st"]


async def test_sso_diag_reports_raw_wecom_fields(
    client: AsyncClient, sso_settings, fake_wecom, make_user
) -> None:
    sso_settings()
    admin = await make_user("boss", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.get("/api/admin/sso/wecom/profile?userid=EMP100", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["profile"]["department"] == [2]
    assert body["department_match"] == {"id": 2, "name": "示例部门"}
    assert body["department_total"] == 1


async def test_sso_diag_requires_admin(
    client: AsyncClient, sso_settings, fake_wecom, make_user
) -> None:
    sso_settings()
    viewer = await make_user("viewer1", "viewer")
    headers = {"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    resp = await client.get("/api/admin/sso/wecom/profile?userid=EMP100", headers=headers)
    assert resp.status_code == 403
