"""M2 验收：admin 用户管理、角色分配、用户属性、权限拒止。"""

from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token
from app.core.seed import ensure_dev_admin
from app.models import User, UserAttribute


async def test_viewer_cannot_access_admin_api(client: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer1", "viewer")
    headers = {"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    resp = await client.get("/api/admin/users", headers=headers)
    assert resp.status_code == 403


async def test_admin_can_list_users(client: AsyncClient, make_user) -> None:
    await make_user("alice", "viewer")
    admin = await make_user("boss", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.get("/api/admin/users", headers=headers)
    assert resp.status_code == 200
    users = resp.json()
    assert {u["name"] for u in users} == {"alice", "boss"}


async def test_admin_update_roles(client: AsyncClient, make_user) -> None:
    target = await make_user("bob", "viewer")
    admin = await make_user("admin2", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.patch(
        f"/api/admin/users/{target.id}/roles",
        json={"roles": ["developer"]},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["roles"] == ["developer"]


async def test_admin_update_unknown_role_rejected(client: AsyncClient, make_user) -> None:
    target = await make_user("carol", "viewer")
    admin = await make_user("admin3", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.patch(
        f"/api/admin/users/{target.id}/roles",
        json={"roles": ["superman"]},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_admin_set_attributes_reflected_in_profile(client: AsyncClient, make_user) -> None:
    target = await make_user("david", "viewer")
    admin = await make_user("admin4", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.put(
        f"/api/admin/users/{target.id}/attributes",
        json={"attributes": {"dept_id": "D001", "region": "east"}},
        headers=headers,
    )
    assert resp.status_code == 200

    me = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {create_access_token(target.id)}"}
    )
    assert me.json()["attributes"] == {"dept_id": "D001", "region": "east"}


async def test_admin_update_missing_user_404(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin5", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    resp = await client.patch(
        "/api/admin/users/99999/roles", json={"roles": ["viewer"]}, headers=headers
    )
    assert resp.status_code == 404


async def test_admin_audit_list(client: AsyncClient, make_user) -> None:
    target = await make_user("erin", "viewer")
    admin = await make_user("admin6", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    await client.patch(
        f"/api/admin/users/{target.id}/roles", json={"roles": ["viewer"]}, headers=headers
    )

    resp = await client.get("/api/admin/audit", headers=headers)
    assert resp.status_code == 200
    actions = [item["action"] for item in resp.json()]
    assert "user.update_roles" in actions

    filtered = await client.get("/api/admin/audit?action=user.update_roles", headers=headers)
    assert {item["action"] for item in filtered.json()} == {"user.update_roles"}


async def test_viewer_cannot_read_audit(client: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer_audit", "viewer")
    resp = await client.get(
        "/api/admin/audit", headers={"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    )
    assert resp.status_code == 403


async def test_ensure_dev_admin_grants_admin_and_all_rows_attr(db_session) -> None:
    """开发管理员种子：admin 角色 + org_code=ALL（否则示例报表查不出数）。"""
    await ensure_dev_admin(db_session, "dev-admin")
    user = await db_session.scalar(select(User).where(User.external_id == "mock:dev-admin"))
    assert user is not None
    attr = await db_session.scalar(
        select(UserAttribute).where(
            UserAttribute.user_id == user.id, UserAttribute.attr_key == "org_code"
        )
    )
    assert attr is not None and attr.attr_value == "ALL"
