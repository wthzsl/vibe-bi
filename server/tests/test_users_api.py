"""可见范围选人接口：按姓名/工号/部门搜索启用中的用户，仅开发者与管理员可用。"""

from httpx import AsyncClient

from app.core.security import create_access_token
from app.models import UserAttribute


def _h(user) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def test_search_users_matches_name_employee_id_and_department(
    client: AsyncClient, make_user, db_session
) -> None:
    dev = await make_user("author_picker", "developer")
    first = await make_user("picker_a", "viewer")
    first.name = "示例用户甲"
    first.department = "示例部门"
    db_session.add(UserAttribute(user_id=first.id, attr_key="employee_id", attr_value="EMP777"))
    second = await make_user("picker_b", "viewer")
    second.name = "示例用户乙"
    inactive = await make_user("picker_c", "viewer")
    inactive.name = "停用账号"
    inactive.status = "inactive"
    await db_session.commit()

    async def search(q: str):
        resp = await client.get("/api/users/search", params={"q": q}, headers=_h(dev))
        assert resp.status_code == 200
        return resp.json()

    by_name = await search("甲")
    assert [item["id"] for item in by_name] == [first.id]
    assert by_name[0]["name"] == "示例用户甲"
    assert by_name[0]["employee_id"] == "EMP777"
    assert by_name[0]["department"] == "示例部门"

    assert [item["id"] for item in await search("EMP777")] == [first.id]
    assert [item["id"] for item in await search("示例部门")] == [first.id]

    # 空关键词列出启用中的用户，停用账号不出现
    active_ids = {item["id"] for item in await search("")}
    assert {dev.id, first.id, second.id} <= active_ids
    assert inactive.id not in active_ids

    # 没有 employee_id 属性时用外部账号兜底（mock:picker_b -> picker_b）
    by_external = await search("picker_b")
    assert [item["id"] for item in by_external] == [second.id]


async def test_search_users_requires_developer_or_admin(client: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer_picker", "viewer")
    resp = await client.get("/api/users/search", params={"q": "示例"}, headers=_h(viewer))
    assert resp.status_code == 403


async def test_search_users_developer_only_filters_candidates(
    client: AsyncClient, make_user
) -> None:
    dev = await make_user("picker_dev", "developer")
    admin = await make_user("picker_admin", "admin")
    viewer = await make_user("picker_viewer", "viewer")

    resp = await client.get(
        "/api/users/search",
        params={"q": "", "developer_only": "true"},
        headers=_h(dev),
    )
    assert resp.status_code == 200
    ids = {item["id"] for item in resp.json()}
    assert {dev.id, admin.id} <= ids
    assert viewer.id not in ids
