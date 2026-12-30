"""用户组：管理端 CRUD、权限隔离，以及报表可见范围按组授权。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.query import get_dashboard_store
from app.core.security import create_access_token
from app.main import app
from app.models import DashboardVisibility
from app.services.dashboard_store import FileDashboardStore
from app.services.gateway import FakeGateway, get_gateway

CONFIG = {
    "name": "示例报表",
    "models": ["ads.example_sales"],
    "queries": {"q_sales": {"sql": "SELECT 1 AS x", "params": []}},
}


@pytest.fixture()
def wired(client: AsyncClient, tmp_path):
    app.dependency_overrides[get_gateway] = lambda: FakeGateway(rows=[])
    app.dependency_overrides[get_dashboard_store] = lambda: FileDashboardStore(tmp_path)
    return client


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create_active_report(client: AsyncClient, token: str, key: str) -> None:
    resp = await client.post(
        "/api/dashboards",
        json={"report_key": key, "name": "示例报表", "config": CONFIG},
        headers=_h(token),
    )
    assert resp.status_code == 201
    patched = await client.patch(
        f"/api/dashboards/{key}/status", json={"status": "active"}, headers=_h(token)
    )
    assert patched.status_code == 200


async def test_group_crud_and_role_isolation(wired: AsyncClient, make_user) -> None:
    """管理员维护用户组；开发者只能读选组列表；查看者一律无权访问。"""
    admin = await make_user("admin_g1", "admin")
    developer = await make_user("dev_g1", "developer")
    viewer = await make_user("viewer_g1", "viewer")
    admin_token = create_access_token(admin.id)
    dev_token = create_access_token(developer.id)
    viewer_token = create_access_token(viewer.id)

    assert (await wired.get("/api/groups", headers=_h(viewer_token))).status_code == 403
    assert (await wired.get("/api/admin/groups", headers=_h(viewer_token))).status_code == 403
    assert (await wired.get("/api/admin/groups", headers=_h(dev_token))).status_code == 403
    assert (await wired.get("/api/groups", headers=_h(dev_token))).json() == []

    created = await wired.post(
        "/api/admin/groups",
        json={"name": "示例用户组", "user_ids": [developer.id, viewer.id]},
        headers=_h(admin_token),
    )
    assert created.status_code == 201
    group = created.json()
    assert group["name"] == "示例用户组"
    assert group["member_count"] == 2
    assert {member["id"] for member in group["members"]} == {developer.id, viewer.id}

    # 重名与不存在的成员都拒绝
    duplicate = await wired.post(
        "/api/admin/groups",
        json={"name": "示例用户组", "user_ids": []},
        headers=_h(admin_token),
    )
    assert duplicate.status_code == 400
    bad_member = await wired.post(
        "/api/admin/groups",
        json={"name": "另一组", "user_ids": [99999]},
        headers=_h(admin_token),
    )
    assert bad_member.status_code == 400

    # 开发者选组列表：能拿到组名与人数，但拿不到成员明细
    options = await wired.get("/api/groups", headers=_h(dev_token))
    assert options.status_code == 200
    assert options.json() == [{"id": group["id"], "name": "示例用户组", "member_count": 2}]

    # 改名并替换成员
    updated = await wired.put(
        f"/api/admin/groups/{group['id']}",
        json={"name": "示例用户组 2", "user_ids": [viewer.id]},
        headers=_h(admin_token),
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "示例用户组 2"
    assert [member["id"] for member in updated.json()["members"]] == [viewer.id]

    # 删除成员账号后，组里自动不再包含他
    deleted_user = await wired.delete(f"/api/admin/users/{viewer.id}", headers=_h(admin_token))
    assert deleted_user.status_code == 204
    listed = await wired.get("/api/admin/groups", headers=_h(admin_token))
    assert listed.json()[0]["member_count"] == 0

    removed = await wired.delete(f"/api/admin/groups/{group['id']}", headers=_h(admin_token))
    assert removed.status_code == 204
    assert (await wired.get("/api/admin/groups", headers=_h(admin_token))).json() == []


async def test_visibility_grants_whole_group(wired: AsyncClient, make_user, db_session) -> None:
    """可见范围选用户组：组内成员可见、组外不可见；成员变动即时生效；删组收回授权。"""
    owner = await make_user("author_g2", "developer")
    owner_token = create_access_token(owner.id)
    admin = await make_user("admin_g2", "admin")
    admin_token = create_access_token(admin.id)
    member = await make_user("member_g2", "viewer")
    member.name = "示例用户A"
    outsider = await make_user("outsider_g2", "viewer")
    outsider.name = "示例用户B"
    await db_session.commit()
    member_token = create_access_token(member.id)
    outsider_token = create_access_token(outsider.id)

    await _create_active_report(wired, owner_token, "group_report")

    created = await wired.post(
        "/api/admin/groups",
        json={"name": "示例业务组", "user_ids": [member.id]},
        headers=_h(admin_token),
    )
    group_id = created.json()["id"]
    group_target = f"group:{group_id}"

    granted = await wired.put(
        "/api/dashboards/group_report/visibility",
        json={"scope": "users", "targets": [group_target]},
        headers=_h(owner_token),
    )
    assert granted.status_code == 200
    assert granted.json()["visibility"] == {"scope": "users", "targets": [group_target]}

    assert (
        await wired.get("/api/dashboards/group_report", headers=_h(member_token))
    ).status_code == 200
    assert (
        await wired.get("/api/dashboards/group_report", headers=_h(outsider_token))
    ).status_code == 403

    # 回显：targets 带 group 前缀，users 为空（组员不展开成指定用户）
    info = await wired.get("/api/dashboards/group_report/visibility", headers=_h(owner_token))
    assert info.json() == {"scope": "users", "targets": [group_target], "users": []}

    # 目录摘要按人计数：组里 1 人 → 指定 1 人
    listed = (await wired.get("/api/dashboards", headers=_h(member_token))).json()
    assert listed[0]["visibility_count"] == 1

    # 把组外用户加进组：立刻可见；移出组：立刻不可见
    await wired.put(
        f"/api/admin/groups/{group_id}",
        json={"name": "示例业务组", "user_ids": [member.id, outsider.id]},
        headers=_h(admin_token),
    )
    assert (
        await wired.get("/api/dashboards/group_report", headers=_h(outsider_token))
    ).status_code == 200
    listed = (await wired.get("/api/dashboards", headers=_h(outsider_token))).json()
    assert listed[0]["visibility_count"] == 2

    await wired.put(
        f"/api/admin/groups/{group_id}",
        json={"name": "示例业务组", "user_ids": [member.id]},
        headers=_h(admin_token),
    )
    assert (
        await wired.get("/api/dashboards/group_report", headers=_h(outsider_token))
    ).status_code == 403

    # 删除用户组：指向它的可见范围授权一并清掉，原组员立即失去访问权
    removed = await wired.delete(f"/api/admin/groups/{group_id}", headers=_h(admin_token))
    assert removed.status_code == 204
    assert (
        await wired.get("/api/dashboards/group_report", headers=_h(member_token))
    ).status_code == 403
    leftover = await db_session.scalar(
        select(DashboardVisibility).where(DashboardVisibility.subject_value == str(group_id))
    )
    assert leftover is None
    info = await wired.get("/api/dashboards/group_report/visibility", headers=_h(owner_token))
    assert info.json() == {"scope": "restricted", "targets": [], "users": []}


async def test_visibility_mixes_users_and_groups_and_rejects_bad_groups(
    wired: AsyncClient, make_user
) -> None:
    """指定用户与用户组可混选；非法组标识与不存在的组返回 400。"""
    owner = await make_user("author_g3", "developer")
    owner_token = create_access_token(owner.id)
    admin = await make_user("admin_g3", "admin")
    admin_token = create_access_token(admin.id)
    direct = await make_user("direct_g3", "viewer")
    in_group = await make_user("ingroup_g3", "viewer")
    await _create_active_report(wired, owner_token, "group_report_mix")

    created = await wired.post(
        "/api/admin/groups",
        json={"name": "混合授权组", "user_ids": [in_group.id]},
        headers=_h(admin_token),
    )
    group_id = created.json()["id"]

    async def put_visibility(payload: dict):
        return await wired.put(
            "/api/dashboards/group_report_mix/visibility", json=payload, headers=_h(owner_token)
        )

    assert (await put_visibility({"scope": "users", "targets": ["group:abc"]})).status_code == 400
    missing = await put_visibility({"scope": "users", "targets": ["group:99999"]})
    assert missing.status_code == 400
    assert "用户组不存在" in missing.json()["detail"]

    mixed = await put_visibility(
        {"scope": "users", "targets": [str(direct.id), f"group:{group_id}"]}
    )
    assert mixed.status_code == 200
    assert mixed.json()["visibility"]["targets"] == [str(direct.id), f"group:{group_id}"]

    assert (
        await wired.get(
            "/api/dashboards/group_report_mix",
            headers=_h(create_access_token(direct.id)),
        )
    ).status_code == 200
    assert (
        await wired.get(
            "/api/dashboards/group_report_mix",
            headers=_h(create_access_token(in_group.id)),
        )
    ).status_code == 200
