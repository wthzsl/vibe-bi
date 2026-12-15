"""M2 验收：admin 用户管理、角色分配、用户属性、权限拒止。"""

from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.core.security import create_access_token
from app.core.seed import ensure_dev_admin, ensure_single_role
from app.models import Role, User, UserAttribute, UserRole, UserToken


def test_seed_dev_admin_disabled_by_default(monkeypatch) -> None:
    """启动补建开发管理员必须显式开启，避免删掉的账号每次重启又回来。"""
    monkeypatch.delenv("SEED_DEV_ADMIN", raising=False)
    assert Settings(_env_file=None).seed_dev_admin is False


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
        json={"role": "developer"},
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
        json={"role": "superman"},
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
        "/api/admin/users/99999/roles", json={"role": "viewer"}, headers=headers
    )
    assert resp.status_code == 404


async def test_admin_audit_list(client: AsyncClient, make_user) -> None:
    target = await make_user("erin", "viewer")
    admin = await make_user("admin6", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    await client.patch(
        f"/api/admin/users/{target.id}/roles", json={"role": "viewer"}, headers=headers
    )

    resp = await client.get("/api/admin/audit", headers=headers)
    assert resp.status_code == 200
    actions = [item["action"] for item in resp.json()["items"]]
    assert "user.update_roles" in actions

    filtered = await client.get("/api/admin/audit?action=user.update_roles", headers=headers)
    assert {item["action"] for item in filtered.json()["items"]} == {"user.update_roles"}


async def test_viewer_cannot_read_audit(client: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer_audit", "viewer")
    resp = await client.get(
        "/api/admin/audit", headers={"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    )
    assert resp.status_code == 403


async def test_admin_create_user_and_login(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin7", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.post(
        "/api/admin/users",
        json={
            "password": "init-pass-123",
            "name": "示例用户",
            "department": "示例部门",
            "employee_id": "EMP001",
            "role": "developer",
        },
        headers=headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["external_id"] == "mock:EMP001"
    assert body["roles"] == ["developer"]
    assert body["attributes"]["employee_id"] == "EMP001"

    login = await client.post(
        "/api/auth/login",
        json={"employee_id": "EMP001", "password": "init-pass-123"},
    )
    assert login.status_code == 200

    # 建号默认写入数据范围 ALL（当前平台未启用数据权限，缺省即全部）
    me = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["attributes"].get("org_code") == "ALL"
    assert me.json()["attributes"].get("employee_id") == "EMP001"


async def test_admin_update_user_employee_id_syncs_login(client: AsyncClient, make_user) -> None:
    user = await make_user("EMP-ORIG", "viewer")
    admin = await make_user("admin_emp", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    changed = await client.patch(
        f"/api/admin/users/{user.id}",
        json={"employee_id": "EMP009"},
        headers=headers,
    )
    assert changed.status_code == 200
    assert changed.json()["attributes"]["employee_id"] == "EMP009"
    # 工号即登录名：外部 ID 跟着工号走
    assert changed.json()["external_id"] == "mock:EMP009"

    # 列表带上工号，管理页可直接显示
    listed = await client.get("/api/admin/users", headers=headers)
    row = next(item for item in listed.json() if item["id"] == user.id)
    assert row["attributes"]["employee_id"] == "EMP009"

    # 旧工号登录失效，新工号可登录
    old = await client.post(
        "/api/auth/login", json={"employee_id": "EMP-ORIG", "password": "pass1234"}
    )
    assert old.status_code == 401
    new = await client.post(
        "/api/auth/login", json={"employee_id": "EMP009", "password": "pass1234"}
    )
    assert new.status_code == 200

    # 工号是登录名，不允许清空
    cleared = await client.patch(
        f"/api/admin/users/{user.id}",
        json={"employee_id": ""},
        headers=headers,
    )
    assert cleared.status_code == 400


async def test_admin_create_user_with_custom_data_scope(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin_scope", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.post(
        "/api/admin/users",
        json={
            "employee_id": "EMP-SCOPE",
            "password": "init-pass-123",
            "role": "viewer",
            "data_scope": "ORG01,ORG02",
        },
        headers=headers,
    )
    assert resp.status_code == 201

    login = await client.post(
        "/api/auth/login",
        json={"employee_id": "EMP-SCOPE", "password": "init-pass-123"},
    )
    me = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert me.json()["attributes"].get("org_code") == "ORG01,ORG02"


async def test_admin_create_duplicate_user_conflict(client: AsyncClient, make_user) -> None:
    await make_user("dup", "viewer")
    admin = await make_user("admin8", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    resp = await client.post(
        "/api/admin/users",
        json={"employee_id": "dup", "password": "init-pass-123", "role": "viewer"},
        headers=headers,
    )
    assert resp.status_code == 409


async def test_admin_reset_password(client: AsyncClient, make_user) -> None:
    target = await make_user("resetme", "viewer", password="old-pass-123")
    admin = await make_user("admin9", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.patch(
        f"/api/admin/users/{target.id}/password",
        json={"password": "new-pass-123"},
        headers=headers,
    )
    assert resp.status_code == 200

    old = await client.post(
        "/api/auth/login", json={"employee_id": "resetme", "password": "old-pass-123"}
    )
    assert old.status_code == 401
    new = await client.post(
        "/api/auth/login", json={"employee_id": "resetme", "password": "new-pass-123"}
    )
    assert new.status_code == 200


async def test_viewer_cannot_create_user(client: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer_create", "viewer")
    headers = {"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    resp = await client.post(
        "/api/admin/users",
        json={"employee_id": "sneaky", "password": "init-pass-123", "role": "admin"},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_admin_update_user_profile(client: AsyncClient, make_user) -> None:
    target = await make_user("frank", "viewer")
    admin = await make_user("admin10", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.patch(
        f"/api/admin/users/{target.id}",
        json={"name": "示例用户", "department": "示例部门"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "示例用户"
    assert resp.json()["department"] == "示例部门"

    listed = await client.get("/api/admin/users", headers=headers)
    assert {u["name"] for u in listed.json()} == {"示例用户", "admin10"}


async def test_admin_update_user_requires_field(client: AsyncClient, make_user) -> None:
    target = await make_user("grace", "viewer")
    admin = await make_user("admin11", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.patch(f"/api/admin/users/{target.id}", json={}, headers=headers)
    assert resp.status_code == 400


async def test_admin_update_profile_missing_user_404(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin12", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    resp = await client.patch("/api/admin/users/99999", json={"name": "x"}, headers=headers)
    assert resp.status_code == 404


async def test_admin_delete_user_revokes_login(client: AsyncClient, make_user) -> None:
    target = await make_user("henry", "viewer")
    admin = await make_user("admin13", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    before = await client.post(
        "/api/auth/login", json={"employee_id": "henry", "password": "pass1234"}
    )
    assert before.status_code == 200

    resp = await client.delete(f"/api/admin/users/{target.id}", headers=headers)
    assert resp.status_code == 204

    after = await client.post(
        "/api/auth/login", json={"employee_id": "henry", "password": "pass1234"}
    )
    assert after.status_code == 401
    stale = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {before.json()['access_token']}"}
    )
    assert stale.status_code == 401

    audit = await client.get("/api/admin/audit?action=user.delete", headers=headers)
    assert audit.json()["items"][0]["target"] == str(target.id)


async def test_admin_delete_user_clears_relations(
    client: AsyncClient, db_session, make_user
) -> None:
    target = await make_user("irene", "developer")
    admin = await make_user("admin14", "admin")
    session = create_access_token(target.id)
    await client.put(
        f"/api/admin/users/{target.id}/attributes",
        json={"attributes": {"dept_id": "D001"}},
        headers={"Authorization": f"Bearer {create_access_token(admin.id)}"},
    )
    token = await client.post(
        "/api/tokens",
        json={"name": "mcp", "expires_days": None},
        headers={"Authorization": f"Bearer {session}"},
    )
    assert token.status_code == 201
    raw = token.json()["token"]

    resp = await client.delete(
        f"/api/admin/users/{target.id}",
        headers={"Authorization": f"Bearer {create_access_token(admin.id)}"},
    )
    assert resp.status_code == 204

    assert await db_session.scalar(select(UserRole).where(UserRole.user_id == target.id)) is None
    assert (
        await db_session.scalar(select(UserAttribute).where(UserAttribute.user_id == target.id))
        is None
    )
    assert await db_session.scalar(select(UserToken).where(UserToken.user_id == target.id)) is None
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {raw}"})
    assert me.status_code == 401


async def test_admin_delete_user_keeps_dashboards_unowned(client: AsyncClient, make_user) -> None:
    owner = await make_user("jack", "developer")
    admin = await make_user("admin15", "admin")
    owner_headers = {"Authorization": f"Bearer {create_access_token(owner.id)}"}
    created = await client.post(
        "/api/dashboards",
        json={"report_key": "keep_me", "name": "留下的看板"},
        headers=owner_headers,
    )
    assert created.status_code == 201

    resp = await client.delete(
        f"/api/admin/users/{owner.id}",
        headers={"Authorization": f"Bearer {create_access_token(admin.id)}"},
    )
    assert resp.status_code == 204

    listed = await client.get(
        "/api/dashboards",
        headers={"Authorization": f"Bearer {create_access_token(admin.id)}"},
    )
    assert listed.status_code == 200
    kept = [d for d in listed.json() if d["report_key"] == "keep_me"]
    assert kept and kept[0]["owner_id"] is None


async def test_admin_cannot_delete_self(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin16", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    resp = await client.delete(f"/api/admin/users/{admin.id}", headers=headers)
    assert resp.status_code == 400


async def test_admin_delete_missing_user_404(client: AsyncClient, make_user) -> None:
    admin = await make_user("admin17", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}
    resp = await client.delete("/api/admin/users/99999", headers=headers)
    assert resp.status_code == 404


async def test_viewer_cannot_delete_user(client: AsyncClient, make_user) -> None:
    target = await make_user("kate", "viewer")
    viewer = await make_user("viewer_del", "viewer")
    headers = {"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    resp = await client.delete(f"/api/admin/users/{target.id}", headers=headers)
    assert resp.status_code == 403


async def test_viewer_cannot_update_user(client: AsyncClient, make_user) -> None:
    target = await make_user("leo", "viewer")
    viewer = await make_user("viewer_upd", "viewer")
    headers = {"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    resp = await client.patch(f"/api/admin/users/{target.id}", json={"name": "x"}, headers=headers)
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


async def test_ensure_dev_admin_sets_password_only_when_missing(db_session) -> None:
    """首次种子写入密码；重启不覆盖管理员后改的密码。"""
    from app.core.passwords import hash_password, verify_password

    await ensure_dev_admin(db_session, "dev-admin", "admin-pass-123")
    user = await db_session.scalar(select(User).where(User.external_id == "mock:dev-admin"))
    assert verify_password("admin-pass-123", user.password_hash)

    user.password_hash = hash_password("changed-pass-456")
    await db_session.commit()
    await ensure_dev_admin(db_session, "dev-admin", "admin-pass-123")
    await db_session.refresh(user)
    assert verify_password("changed-pass-456", user.password_hash)


async def test_admin_update_role_replaces_existing(
    client: AsyncClient, make_user, db_session
) -> None:
    """改角色是替换：改完只剩新角色一条。"""
    target = await make_user("role_swap", "viewer")
    admin = await make_user("admin_role1", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.patch(
        f"/api/admin/users/{target.id}/roles",
        json={"role": "developer"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["roles"] == ["developer"]

    rows = (await db_session.scalars(select(UserRole).where(UserRole.user_id == target.id))).all()
    assert len(rows) == 1


async def test_admin_role_payload_is_single_value(client: AsyncClient, make_user) -> None:
    """旧的多角色格式被拒，避免静默按默认角色处理。"""
    target = await make_user("role_legacy", "viewer")
    admin = await make_user("admin_role2", "admin")
    headers = {"Authorization": f"Bearer {create_access_token(admin.id)}"}

    resp = await client.patch(
        f"/api/admin/users/{target.id}/roles",
        json={"roles": ["viewer"]},
        headers=headers,
    )
    assert resp.status_code == 422


async def test_ensure_single_role_keeps_highest(db_session, make_user) -> None:
    """存量多角色收敛：保留最高（管理 > 开发 > 查看）。"""
    user = await make_user("legacy_multi", "viewer")
    roles = {
        code: await db_session.scalar(select(Role).where(Role.code == code))
        for code in ("developer", "admin")
    }
    db_session.add_all(
        [
            UserRole(user_id=user.id, role_id=roles["developer"].id),
            UserRole(user_id=user.id, role_id=roles["admin"].id),
        ]
    )
    await db_session.commit()

    await ensure_single_role(db_session)

    codes = (
        await db_session.scalars(
            select(Role.code)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id)
        )
    ).all()
    assert list(codes) == ["admin"]
