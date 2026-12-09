"""部门字典：Doris 组织维表同步与用户部门→org_code 映射。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models import Department, UserAttribute
from app.services.gateway import FakeGateway, get_gateway


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def wired(client: AsyncClient, monkeypatch):
    """同步 SQL 走桩配置，Doris 用 FakeGateway 返回两行部门。"""
    settings = get_settings()
    monkeypatch.setattr(settings, "departments_sync_sql", "select code, name from org_dim")
    gateway = FakeGateway(
        rows=[{"code": "D001", "name": "示例部门"}, {"code": "D002", "name": "示例二部"}]
    )
    app.dependency_overrides[get_gateway] = lambda: gateway
    yield client
    app.dependency_overrides.pop(get_gateway, None)


async def test_sync_rejects_when_sql_not_configured(
    client: AsyncClient, make_user, monkeypatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "departments_sync_sql", "")
    admin = await make_user("dept_admin0", "admin")

    resp = await client.post(
        "/api/admin/departments/sync", headers=_h(create_access_token(admin.id))
    )
    assert resp.status_code == 400
    assert "DEPARTMENTS_SYNC_SQL" in resp.json()["detail"]


async def test_sync_upserts_departments(wired: AsyncClient, make_user, db_session) -> None:
    admin = await make_user("dept_admin1", "admin")
    token = create_access_token(admin.id)

    resp = await wired.post("/api/admin/departments/sync", headers=_h(token))
    assert resp.status_code == 200
    assert resp.json()["synced"] == 2

    listed = await wired.get("/api/admin/departments", headers=_h(token))
    assert listed.json() == [
        {"code": "D001", "name": "示例部门"},
        {"code": "D002", "name": "示例二部"},
    ]

    # 重复同步只更新，不产生重复行
    await wired.post("/api/admin/departments/sync", headers=_h(token))
    rows = (await db_session.scalars(select(Department))).all()
    assert len(rows) == 2


async def test_update_user_department_maps_org_code(
    wired: AsyncClient, make_user, db_session
) -> None:
    admin = await make_user("dept_admin2", "admin")
    target = await make_user("dept_user", "viewer")
    db_session.add(Department(code="D001", name="示例部门"))
    await db_session.commit()

    resp = await wired.patch(
        f"/api/admin/users/{target.id}",
        json={"department": "示例部门"},
        headers=_h(create_access_token(admin.id)),
    )
    assert resp.status_code == 200

    attr = await db_session.scalar(
        select(UserAttribute).where(
            UserAttribute.user_id == target.id, UserAttribute.attr_key == "org_code"
        )
    )
    assert attr is not None
    assert attr.attr_value == "D001"


async def test_update_user_unknown_department_rejected(
    wired: AsyncClient, make_user, db_session
) -> None:
    admin = await make_user("dept_admin3", "admin")
    target = await make_user("dept_user2", "viewer")
    # 部门字典非空时，名称必须能在字典里找到，避免写错部门导致行级权限错乱
    db_session.add(Department(code="D001", name="示例部门"))
    await db_session.commit()

    resp = await wired.patch(
        f"/api/admin/users/{target.id}",
        json={"department": "不存在的部门"},
        headers=_h(create_access_token(admin.id)),
    )
    assert resp.status_code == 400
    assert "部门不存在" in resp.json()["detail"]


async def test_update_user_department_without_dict_keeps_org_code(
    wired: AsyncClient, make_user, db_session
) -> None:
    """部门字典还没同步时不阻断保存，保留原 org_code。"""
    admin = await make_user("dept_admin4", "admin")
    target = await make_user("dept_user3", "viewer")
    db_session.add(UserAttribute(user_id=target.id, attr_key="org_code", attr_value="OLD"))
    await db_session.commit()

    resp = await wired.patch(
        f"/api/admin/users/{target.id}",
        json={"department": "任意部门"},
        headers=_h(create_access_token(admin.id)),
    )
    assert resp.status_code == 200
    attr = await db_session.scalar(
        select(UserAttribute).where(
            UserAttribute.user_id == target.id, UserAttribute.attr_key == "org_code"
        )
    )
    assert attr is not None
    assert attr.attr_value == "OLD"
