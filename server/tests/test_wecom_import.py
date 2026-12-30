"""企微通讯录全量导入：建号给业务用户、已有账号跳过、dry-run 不落库。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.core.identity import wecom as wecom_module
from app.core.identity.wecom import WeComProvider
from app.core.security import create_access_token
from app.models import Role, User, UserAttribute, UserRole

WECOM_BASE = {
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
def wecom_settings(monkeypatch):
    def _apply(**overrides):
        values = {**WECOM_BASE, **overrides}
        settings = Settings(_env_file=None, **values)
        monkeypatch.setattr("app.api.admin.get_settings", lambda: settings)
        wecom_module._token_cache.clear()
        wecom_module._dept_cache.clear()
        return settings

    return _apply


@pytest.fixture()
def fake_directory(monkeypatch):
    """替换企微 HTTP 出口：两个部门，示例用户B 同时挂在两个部门下验证去重。"""

    async def fake_get_json(self, path, params, *, with_token):
        if path == "/cgi-bin/gettoken":
            return {"errcode": 0, "access_token": "tk", "expires_in": 7200}
        if path == "/cgi-bin/department/list":
            return {
                "errcode": 0,
                "department": [{"id": 1, "name": "示例部门"}, {"id": 2, "name": "示例二部"}],
            }
        if path == "/cgi-bin/user/list":
            if str(params["department_id"]) == "1":
                return {
                    "errcode": 0,
                    "userlist": [
                        {"userid": "EMP001", "name": "示例用户A", "department": [1]},
                        {"userid": "EMP002", "name": "示例用户B", "department": [1, 2]},
                    ],
                }
            return {
                "errcode": 0,
                "userlist": [
                    {"userid": "EMP002", "name": "示例用户B", "department": [1, 2]},
                    {"userid": "EMP003", "name": "示例用户C", "department": [2]},
                ],
            }
        raise AssertionError(f"未预期的企微接口: {path}")

    monkeypatch.setattr(WeComProvider, "_get_json", fake_get_json)


async def _admin_headers(db_session, make_user) -> dict:
    admin = await make_user("import-admin", "admin")
    return {"Authorization": f"Bearer {create_access_token(admin.id)}"}


async def _existing_employee(db_session) -> User:
    """已有本地账号：没有 wecom 绑定，但属性里带工号 EMP002。"""
    user = User(external_id="mock:EMP002", name="已有用户")
    db_session.add(user)
    await db_session.flush()
    role = await db_session.scalar(select(Role).where(Role.code == "viewer"))
    db_session.add(UserRole(user_id=user.id, role_id=role.id))
    db_session.add(UserAttribute(user_id=user.id, attr_key="employee_id", attr_value="EMP002"))
    await db_session.commit()
    return user


async def test_import_creates_missing_as_viewer_and_skips_existing(
    client: AsyncClient, db_session, make_user, wecom_settings, fake_directory
) -> None:
    wecom_settings()
    await _existing_employee(db_session)
    headers = await _admin_headers(db_session, make_user)

    resp = await client.post("/api/admin/users/import-wecom", json={}, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {"members": 3, "created": 2, "skipped": 1, "dry_run": False}

    created = {
        u.external_id: u
        for u in (await db_session.scalars(select(User))).all()
        if u.external_id.startswith("wecom:")
    }
    assert set(created) == {"wecom:EMP001", "wecom:EMP003"}
    assert created["wecom:EMP001"].name == "示例用户A"
    assert created["wecom:EMP001"].department == "示例部门"
    assert created["wecom:EMP003"].department == "示例二部"
    assert created["wecom:EMP001"].auth_provider == "wecom"

    role_rows = (
        await db_session.execute(
            select(UserRole.user_id, Role.code).join(Role, Role.id == UserRole.role_id)
        )
    ).all()
    roles = dict(role_rows)
    assert roles[created["wecom:EMP001"].id] == "viewer"
    assert roles[created["wecom:EMP003"].id] == "viewer"

    attrs = {
        (row.user_id, row.attr_key): row.attr_value
        for row in (await db_session.scalars(select(UserAttribute))).all()
    }
    assert attrs[(created["wecom:EMP001"].id, "employee_id")] == "EMP001"


async def test_import_is_idempotent(
    client: AsyncClient, db_session, make_user, wecom_settings, fake_directory
) -> None:
    wecom_settings()
    headers = await _admin_headers(db_session, make_user)

    first = await client.post("/api/admin/users/import-wecom", json={}, headers=headers)
    assert first.json()["created"] == 3
    second = await client.post("/api/admin/users/import-wecom", json={}, headers=headers)
    assert second.json() == {"members": 3, "created": 0, "skipped": 3, "dry_run": False}


async def test_import_dry_run_does_not_write(
    client: AsyncClient, db_session, make_user, wecom_settings, fake_directory
) -> None:
    wecom_settings()
    headers = await _admin_headers(db_session, make_user)

    resp = await client.post(
        "/api/admin/users/import-wecom", json={"dry_run": True}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json() == {"members": 3, "created": 3, "skipped": 0, "dry_run": True}
    assert await db_session.scalar(select(User).where(User.external_id == "wecom:EMP001")) is None


async def test_import_requires_admin(client: AsyncClient, make_user, wecom_settings) -> None:
    wecom_settings()
    viewer = await make_user("plain-viewer", "viewer")
    headers = {"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    resp = await client.post("/api/admin/users/import-wecom", json={}, headers=headers)
    assert resp.status_code == 403


async def test_import_rejects_when_wecom_disabled(
    client: AsyncClient, db_session, make_user, wecom_settings
) -> None:
    wecom_settings(auth_providers="local")
    headers = await _admin_headers(db_session, make_user)
    resp = await client.post("/api/admin/users/import-wecom", json={}, headers=headers)
    assert resp.status_code == 404
