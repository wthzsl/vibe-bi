"""M4 验收：报表配置 API（保存校验/版本/上线下线/回滚/可见范围/分享/审计）。"""

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.query import get_dashboard_store
from app.main import app
from app.models import AuditLog, Dashboard, DashboardVersion, Share, UserAttribute
from app.services.dashboard_store import FileDashboardStore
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
    "export": {
        "enabled": True,
        "queries": ["q_sales"],
        "column_labels": {"dept_id": "部门", "total": "合计"},
    },
}

BAD_CONFIG = {
    "name": "坏报表",
    "models": ["secret.secret_table"],
    "queries": {"q_bad": {"sql": "SELECT * FROM secret.secret_table", "params": []}},
}

VALID_HTML = (
    '<html><body><div id="x"></div>'
    "<script>window.vibeQuery('q_sales', {start: '2026-10-01'}).then"
    "(r => {document.getElementById('x').textContent = r.length;});</script>"
    "</body></html>"
)


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(rows=[{"dept_id": "D001", "total": 100}])


@pytest.fixture()
def wired(client: AsyncClient, tmp_path, fake_gateway: FakeGateway):
    """网关走 FakeGateway + 本地空目录兜底。"""
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    app.dependency_overrides[get_dashboard_store] = lambda: FileDashboardStore(tmp_path)
    return client


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create(
    client: AsyncClient, user, token: str, key: str = "sales", config: dict | None = CONFIG
) -> dict:
    resp = await client.post(
        "/api/dashboards",
        json={"report_key": key, "name": "销售报表", "config": config},
        headers=_h(token),
    )
    return {"status": resp.status_code, "body": resp.json()}


async def test_create_and_get_dashboard(wired: AsyncClient, make_user) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author", "developer")
    token = create_access_token(owner.id)
    created = await _create(wired, owner, token)

    assert created["status"] == 201
    assert created["body"]["status"] == "offline"
    # 新建即写入 v1 快照并指向它，但保持下线：显式上线后才对业务用户可见
    assert created["body"]["current_version"]["version"] == 1

    got = await wired.get("/api/dashboards/sales", headers=_h(token))
    assert got.status_code == 200
    assert got.json()["config"]["queries"]["q_sales"]["params"] == ["start"]


async def test_create_accepts_table_outside_old_whitelist(wired: AsyncClient, make_user) -> None:
    """表级权限交给 Doris 只读账号：保存期不再拦截非白名单表。"""
    from app.core.security import create_access_token

    owner = await make_user("author2", "developer")
    created = await _create(wired, owner, create_access_token(owner.id), config=BAD_CONFIG)
    assert created["status"] == 201


async def test_viewer_cannot_create(wired: AsyncClient, make_user) -> None:
    from app.core.security import create_access_token

    viewer = await make_user("viewer1", "viewer")
    created = await _create(wired, viewer, create_access_token(viewer.id), key="sales2")
    assert created["status"] == 403


async def test_save_moves_pointer_and_keeps_online(wired: AsyncClient, make_user) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author3", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales3")

    # 已上线报表保存新版本：指针前进、状态保持上线，业务用户不受影响
    await wired.patch("/api/dashboards/sales3/status", json={"status": "active"}, headers=_h(token))
    granted = await wired.put(
        "/api/dashboards/sales3/visibility",
        json={"scope": "all", "targets": []},
        headers=_h(token),
    )
    assert granted.status_code == 200
    renamed = {**CONFIG, "name": "销售报表 v2"}
    resp = await wired.put(
        "/api/dashboards/sales3", json={"config": renamed, "note": "改标题"}, headers=_h(token)
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "active"
    assert resp.json()["current_version"]["version"] == 2

    viewer = await make_user("viewer3", "viewer")
    visible = await wired.get("/api/dashboards/sales3", headers=_h(create_access_token(viewer.id)))
    assert visible.status_code == 200
    assert visible.json()["config"]["name"] == "销售报表 v2"

    versions = await wired.get("/api/dashboards/sales3/versions", headers=_h(token))
    assert [v["version"] for v in versions.json()] == [2, 1]


async def test_rollback_restores_old_config(wired: AsyncClient, make_user) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author5", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales5")

    changed = {**CONFIG, "name": "改坏了"}
    await wired.put("/api/dashboards/sales5", json={"config": changed}, headers=_h(token))
    await wired.patch("/api/dashboards/sales5/status", json={"status": "active"}, headers=_h(token))

    versions = await wired.get("/api/dashboards/sales5/versions", headers=_h(token))
    v1 = [v for v in versions.json() if v["version"] == 1][0]

    rolled = await wired.post(
        "/api/dashboards/sales5/rollback", json={"version_id": v1["id"]}, headers=_h(token)
    )
    assert rolled.status_code == 200
    body = rolled.json()
    assert body["config"]["name"] == "销售报表"  # 回到 v1 配置
    assert body["status"] == "active"  # 回滚覆盖线上内容，状态不变
    assert body["current_version"]["version"] == 3  # 回滚也追加版本
    assert body["current_version"]["is_current"] is True


async def test_save_prunes_versions_beyond_retention(
    wired: AsyncClient, make_user, db_session
) -> None:
    """留存裁剪：每次保存后单条报表只留最近 5 个版本（含当前），更早的物理删除。"""
    from app.core.security import create_access_token

    owner = await make_user("author_prune", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="prune1")

    for i in range(2, 9):
        await wired.put(
            "/api/dashboards/prune1",
            json={"config": {**CONFIG, "name": f"第{i}版"}},
            headers=_h(token),
        )

    versions = await wired.get("/api/dashboards/prune1/versions", headers=_h(token))
    assert [v["version"] for v in versions.json()] == [8, 7, 6, 5, 4]
    assert [v for v in versions.json() if v["is_current"]][0]["version"] == 8

    remaining = await db_session.scalars(
        select(DashboardVersion.version).where(
            DashboardVersion.dashboard_id
            == (
                await db_session.scalar(
                    select(Dashboard.id).where(Dashboard.report_key == "prune1")
                )
            )
        )
    )
    assert sorted(remaining.all()) == [4, 5, 6, 7, 8]

    logs = (
        await db_session.scalars(
            select(AuditLog).where(AuditLog.action == "dashboard.prune_versions")
        )
    ).all()
    assert logs and any('"pruned": [1]' in log.detail for log in logs)


async def test_prune_keeps_current_version_after_rollback(wired: AsyncClient, make_user) -> None:
    """回滚追加新版本时，当前版本始终保留，总条数仍不超过留存数。"""
    from app.core.security import create_access_token

    owner = await make_user("author_prune2", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="prune2")
    for i in range(2, 7):
        await wired.put(
            "/api/dashboards/prune2",
            json={"config": {**CONFIG, "name": f"第{i}版"}},
            headers=_h(token),
        )

    versions = await wired.get("/api/dashboards/prune2/versions", headers=_h(token))
    v3 = [v for v in versions.json() if v["version"] == 3][0]
    rolled = await wired.post(
        "/api/dashboards/prune2/rollback", json={"version_id": v3["id"]}, headers=_h(token)
    )
    assert rolled.json()["current_version"]["version"] == 7

    listed = await wired.get("/api/dashboards/prune2/versions", headers=_h(token))
    assert [v["version"] for v in listed.json()] == [7, 6, 5, 4, 3]
    assert [v for v in listed.json() if v["is_current"]][0]["version"] == 7


async def test_new_report_defaults_to_restricted(wired: AsyncClient, make_user) -> None:
    """新报表默认仅开发者和管理员可见：业务用户目录/详情都看不到，显式放开才可见。"""
    from app.core.security import create_access_token

    owner = await make_user("author6", "developer")
    token = create_access_token(owner.id)
    created = await _create(wired, owner, token, key="sales6")
    assert created["body"]["visibility"] == {"scope": "restricted", "targets": []}
    await wired.patch("/api/dashboards/sales6/status", json={"status": "active"}, headers=_h(token))

    viewer = await make_user("viewer6", "viewer")
    viewer_token = create_access_token(viewer.id)

    assert (await wired.get("/api/dashboards/sales6", headers=_h(viewer_token))).status_code == 403
    assert (await wired.get("/api/dashboards", headers=_h(viewer_token))).json() == []
    assert (
        await wired.get("/api/dashboards/sales6/asset", headers=_h(viewer_token))
    ).status_code == 403

    # 目录里对开发者可见，并带出可见范围摘要
    listed = (await wired.get("/api/dashboards", headers=_h(token))).json()
    assert listed[0]["visibility_scope"] == "restricted"
    assert listed[0]["visibility_count"] == 0

    turned_on = await wired.put(
        "/api/dashboards/sales6/visibility",
        json={"scope": "all", "targets": []},
        headers=_h(token),
    )
    assert turned_on.status_code == 200
    assert turned_on.json()["visibility"] == {"scope": "all", "targets": []}
    assert (await wired.get("/api/dashboards/sales6", headers=_h(viewer_token))).status_code == 200

    # 收回到默认：业务用户立刻不可见
    revoked = await wired.put(
        "/api/dashboards/sales6/visibility",
        json={"scope": "restricted", "targets": []},
        headers=_h(token),
    )
    assert revoked.status_code == 200
    assert (await wired.get("/api/dashboards/sales6", headers=_h(viewer_token))).status_code == 403


async def test_visibility_grants_specified_users(wired: AsyncClient, make_user, db_session) -> None:
    """指定用户：按平台用户 id 授权业务用户，支持回显姓名/工号，并可随时撤销。"""
    from app.core.security import create_access_token

    owner = await make_user("author6c", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales6c")
    await wired.patch(
        "/api/dashboards/sales6c/status", json={"status": "active"}, headers=_h(token)
    )

    viewer = await make_user("viewer6c", "viewer")
    viewer.name = "示例用户"
    db_session.add(UserAttribute(user_id=viewer.id, attr_key="employee_id", attr_value="EMP100"))
    await db_session.commit()
    viewer_token = create_access_token(viewer.id)

    resp = await wired.put(
        "/api/dashboards/sales6c/visibility",
        json={"scope": "users", "targets": [str(viewer.id)]},
        headers=_h(token),
    )
    assert resp.status_code == 200
    assert resp.json()["visibility"] == {"scope": "users", "targets": [str(viewer.id)]}
    assert (await wired.get("/api/dashboards/sales6c", headers=_h(viewer_token))).status_code == 200

    listed = (await wired.get("/api/dashboards", headers=_h(viewer_token))).json()
    assert len(listed) == 1
    assert listed[0]["visibility_scope"] == "restricted"
    assert listed[0]["visibility_count"] == 1

    info = await wired.get("/api/dashboards/sales6c/visibility", headers=_h(token))
    assert info.status_code == 200
    body = info.json()
    assert body["scope"] == "users"
    assert body["targets"] == [str(viewer.id)]
    assert body["users"] == [
        {
            "id": viewer.id,
            "name": "示例用户",
            "employee_id": "EMP100",
            "department": None,
        }
    ]

    # 其他开发者不受指定用户限制，始终能看到已上线报表
    peer = await make_user("peer6c", "developer")
    assert (
        await wired.get("/api/dashboards/sales6c", headers=_h(create_access_token(peer.id)))
    ).status_code == 200

    revoked = await wired.put(
        "/api/dashboards/sales6c/visibility",
        json={"scope": "restricted", "targets": []},
        headers=_h(token),
    )
    assert revoked.status_code == 200
    assert (await wired.get("/api/dashboards/sales6c", headers=_h(viewer_token))).status_code == 403
    info = await wired.get("/api/dashboards/sales6c/visibility", headers=_h(token))
    assert info.json() == {"scope": "restricted", "targets": [], "users": []}


async def test_visibility_rejects_invalid_targets_and_legacy_scopes(
    wired: AsyncClient, make_user, db_session
) -> None:
    """只接受 all/restricted/users；写接口拒绝旧的按角色/部门/姓名配置与非法用户。"""
    from app.core.security import create_access_token

    owner = await make_user("author6d", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales6d")

    async def put_visibility(payload: dict):
        return await wired.put(
            "/api/dashboards/sales6d/visibility", json=payload, headers=_h(token)
        )

    legacy = await put_visibility({"scope": "roles", "targets": ["admin"]})
    assert legacy.status_code == 400
    assert "不再支持" in legacy.json()["detail"]
    assert (
        await put_visibility({"scope": "departments", "targets": ["示例部门"]})
    ).status_code == 400
    assert (await put_visibility({"scope": "names", "targets": ["示例用户"]})).status_code == 400

    # 指定用户校验：空列表 422、非数字 400、不存在 400、停用 400
    assert (await put_visibility({"scope": "users", "targets": []})).status_code == 422
    assert (await put_visibility({"scope": "users", "targets": ["abc"]})).status_code == 400
    assert (await put_visibility({"scope": "users", "targets": ["99999"]})).status_code == 400

    inactive = await make_user("viewer6d", "viewer")
    inactive.status = "inactive"
    await db_session.commit()
    blocked = await put_visibility({"scope": "users", "targets": [str(inactive.id)]})
    assert blocked.status_code == 400
    assert "停用" in blocked.json()["detail"]


async def test_offline_hidden_from_viewer(wired: AsyncClient, make_user) -> None:
    """保存后还没上线的报表对 viewer 隐身。"""
    from app.core.security import create_access_token

    owner = await make_user("author7", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales7")

    viewer = await make_user("viewer7", "viewer")
    resp = await wired.get("/api/dashboards/sales7", headers=_h(create_access_token(viewer.id)))
    assert resp.status_code == 403


async def test_other_developer_cannot_edit(wired: AsyncClient, make_user) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author8", "developer")
    await _create(wired, owner, create_access_token(owner.id), key="sales8")

    other = await make_user("author8b", "developer")
    resp = await wired.put(
        "/api/dashboards/sales8", json={"config": CONFIG}, headers=_h(create_access_token(other.id))
    )
    assert resp.status_code == 403


async def test_owner_transfer_locks_old_owner_and_audits(
    wired: AsyncClient, make_user, db_session
) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author_t1", "developer")
    new_owner = await make_user("author_t2", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales_t1")

    resp = await wired.post(
        "/api/dashboards/sales_t1/transfer-owner",
        json={"user_id": new_owner.id},
        headers=_h(token),
    )
    assert resp.status_code == 200
    assert resp.json()["owner_id"] == new_owner.id

    # 原负责人失去修改权，新负责人可以修改
    old_save = await wired.put(
        "/api/dashboards/sales_t1", json={"config": CONFIG}, headers=_h(token)
    )
    assert old_save.status_code == 403
    new_token = create_access_token(new_owner.id)
    new_save = await wired.put(
        "/api/dashboards/sales_t1", json={"config": CONFIG}, headers=_h(new_token)
    )
    assert new_save.status_code == 200

    log = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "dashboard.transfer_owner")
    )
    assert log is not None
    assert log.target == "sales_t1"
    assert log.user_id == owner.id
    assert json.loads(log.detail) == {"from_owner_id": owner.id, "to_owner_id": new_owner.id}


async def test_owner_transfer_permissions_and_target_checks(
    wired: AsyncClient, make_user
) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author_t3", "developer")
    other_dev = await make_user("author_t4", "developer")
    viewer = await make_user("viewer_t1", "viewer")
    admin = await make_user("admin_t1", "admin")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales_t2")

    async def transfer(caller, target_id: int):
        return await wired.post(
            "/api/dashboards/sales_t2/transfer-owner",
            json={"user_id": target_id},
            headers=_h(create_access_token(caller.id)),
        )

    # 其他开发者（非 owner / admin）不能转让
    assert (await transfer(other_dev, other_dev.id)).status_code == 403
    # 目标必须是启用中的开发者或管理员
    assert (await transfer(owner, viewer.id)).status_code == 400
    assert (await transfer(owner, owner.id)).status_code == 400
    assert (await transfer(owner, 999999)).status_code == 400
    # admin 可以代为转让
    resp = await transfer(admin, other_dev.id)
    assert resp.status_code == 200
    assert resp.json()["owner_id"] == other_dev.id


async def test_dashboard_name_unique_excluding_archived(
    wired: AsyncClient, make_user
) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author_n1", "developer")
    other = await make_user("author_n2", "developer")
    token = create_access_token(owner.id)
    other_token = create_access_token(other.id)
    await _create(wired, owner, token, key="sales_n1")

    # 不同 report_key 但同名：409
    dup = await _create(wired, other, other_token, key="sales_n2")
    assert dup["status"] == 409
    assert "已存在" in dup["body"]["detail"]

    # 改名（保存新版本时带 name）撞名：409
    renamed = CONFIG | {"name": "销售报表"}
    other_created = await _create(
        wired, other, other_token, key="sales_n3", config=CONFIG | {"name": "另一张报表"}
    )
    assert other_created["status"] == 201
    conflict_save = await wired.put(
        "/api/dashboards/sales_n3", json={"config": renamed}, headers=_h(other_token)
    )
    assert conflict_save.status_code == 409
    # 保存配置名与自身一致不受影响
    same_save = await wired.put(
        "/api/dashboards/sales_n1", json={"config": CONFIG}, headers=_h(token)
    )
    assert same_save.status_code == 200

    # 原报表删除（archived）后名称释放，可重新使用
    await wired.patch(
        "/api/dashboards/sales_n1/status", json={"status": "archived"}, headers=_h(token)
    )
    reused = await _create(wired, other, other_token, key="sales_n4")
    assert reused["status"] == 201

    # 恢复已删除报表时名称已被占用：409
    restore = await wired.patch(
        "/api/dashboards/sales_n1/status", json={"status": "offline"}, headers=_h(token)
    )
    assert restore.status_code == 409


async def test_share_requires_online_and_rejects_real_mode(
    wired: AsyncClient, make_user, db_session
) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author9", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales9")

    # 还没上线不能生成分享链接
    resp = await wired.post("/api/dashboards/sales9/share", json={}, headers=_h(token))
    assert resp.status_code == 400
    assert (await db_session.scalars(select(Share))).all() == []

    # 分享模式只有 link（免登录只读），不接受“真实数据”之类非法取值
    real = await wired.post(
        "/api/dashboards/sales9/share", json={"mode": "real"}, headers=_h(token)
    )
    assert real.status_code == 422


async def test_query_api_serves_online_config(
    wired: AsyncClient, make_user, db_session, fake_gateway: FakeGateway
) -> None:
    """上线后查询网关读库内快照，行级过滤照常注入。"""
    from app.core.security import create_access_token

    # 本用例走真实依赖（库内当前版本），去掉文件兜底桩
    app.dependency_overrides.pop(get_dashboard_store, None)

    owner = await make_user("author10", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales10")
    await wired.patch(
        "/api/dashboards/sales10/status", json={"status": "active"}, headers=_h(token)
    )

    analyst = await make_user("analyst10", "viewer")
    db_session.add(UserAttribute(user_id=analyst.id, attr_key="dept_id", attr_value="D007"))
    await db_session.commit()
    analyst_token = create_access_token(analyst.id)
    payload = {"report_id": "sales10", "query_id": "q_sales", "params": {"start": "2026-10-01"}}

    # 默认仅开发者和管理员可见：业务用户取数/导出都被拒
    assert (
        await wired.post("/api/query", json=payload, headers=_h(analyst_token))
    ).status_code == 403
    assert (
        await wired.post("/api/query/export/csv", json=payload, headers=_h(analyst_token))
    ).status_code == 403
    assert fake_gateway.calls == []

    granted = await wired.put(
        "/api/dashboards/sales10/visibility",
        json={"scope": "users", "targets": [str(analyst.id)]},
        headers=_h(token),
    )
    assert granted.status_code == 200

    resp = await wired.post("/api/query", json=payload, headers=_h(analyst_token))
    assert resp.status_code == 200
    sql, params = fake_gateway.calls[0]
    assert "dept_id IN (%s)" in sql
    assert params == ("D007", "2026-10-01")

    exported = await wired.post("/api/query/export/csv", json=payload, headers=_h(analyst_token))
    assert exported.status_code == 200


async def test_query_and_export_preview_offline_report(
    wired: AsyncClient, make_user, db_session, fake_gateway: FakeGateway
) -> None:
    """已下线（尚未上线）：作者能在平台取数/导出预览；其他开发者与业务用户按不存在处理。"""
    from app.core.security import create_access_token

    app.dependency_overrides.pop(get_dashboard_store, None)

    owner = await make_user("author19", "developer")
    token = create_access_token(owner.id)
    await _create(wired, owner, token, key="sales19")
    db_session.add(UserAttribute(user_id=owner.id, attr_key="dept_id", attr_value="D019"))
    await db_session.commit()

    payload = {"report_id": "sales19", "query_id": "q_sales", "params": {"start": "2026-11-01"}}
    ok = await wired.post("/api/query", json=payload, headers=_h(token))
    assert ok.status_code == 200
    assert ok.json()["rows"] == [{"dept_id": "D001", "total": 100}]

    exported = await wired.post("/api/query/export/csv", json=payload, headers=_h(token))
    assert exported.status_code == 200
    assert "部门" in exported.text

    peer = await make_user("author19b", "developer")
    assert (
        await wired.post("/api/query", json=payload, headers=_h(create_access_token(peer.id)))
    ).status_code == 404
    viewer = await make_user("viewer19", "viewer")
    assert (
        await wired.post("/api/query", json=payload, headers=_h(create_access_token(viewer.id)))
    ).status_code == 404


async def test_version_snapshot_stored_as_json(wired: AsyncClient, make_user, db_session) -> None:
    from app.core.security import create_access_token

    owner = await make_user("author11", "developer")
    await _create(wired, owner, create_access_token(owner.id), key="sales11")

    version = await db_session.scalar(
        select(DashboardVersion).where(DashboardVersion.dashboard_id == 1)
    )
    assert json.loads(version.config_json)["queries"]["q_sales"]["cache_ttl"] == 0


async def _owner_token(client, make_user, key):
    from app.core.security import create_access_token

    owner = await make_user(key, "developer")
    return owner, create_access_token(owner.id)


async def test_asset_upload_preview_and_serve(wired: AsyncClient, make_user) -> None:
    owner, token = await _owner_token(wired, make_user, "asset_a")
    await _create(wired, owner, token, key="asset_a")

    up = await wired.put(
        "/api/dashboards/asset_a/asset",
        json={"manifest": CONFIG, "html": VALID_HTML, "note": "上传资产"},
        headers=_h(token),
    )
    assert up.status_code == 200
    assert up.json()["version"] == 2

    # 保存后仍是下线：作者可在平台预览当前快照
    draft = await wired.get("/api/dashboards/asset_a/asset", headers=_h(token))
    assert draft.status_code == 200
    assert draft.json()["manifest"]["models"] == ["ads.ads_sales"]

    # 已下线报表对开发者可见（排障），业务用户看不到
    from app.core.security import create_access_token

    peer = await make_user("peer_asset_a", "developer")
    peer_resp = await wired.get(
        "/api/dashboards/asset_a/asset", headers=_h(create_access_token(peer.id))
    )
    assert peer_resp.status_code == 200
    viewer = await make_user("viewer_asset_a", "viewer")
    viewer_resp = await wired.get(
        "/api/dashboards/asset_a/asset", headers=_h(create_access_token(viewer.id))
    )
    assert viewer_resp.status_code == 403

    pub = await wired.patch(
        "/api/dashboards/asset_a/status", json={"status": "active"}, headers=_h(token)
    )
    assert pub.status_code == 200

    got = await wired.get("/api/dashboards/asset_a/asset", headers=_h(token))
    assert got.status_code == 200
    assert got.json()["entry"] == "index.html"
    assert "window.vibeQuery" in got.json()["html"]
    assert got.json()["manifest"]["models"] == ["ads.ads_sales"]


async def test_asset_without_uploaded_html_returns_404(wired: AsyncClient, make_user) -> None:
    """新建但没上传过 HTML 时，作者预览也拿不到可用资产。"""
    owner, token = await _owner_token(wired, make_user, "asset_b")
    await _create(wired, owner, token, key="asset_b")
    resp = await wired.get("/api/dashboards/asset_b/asset", headers=_h(token))
    assert resp.status_code == 404
    assert "还没有保存版本" in resp.json()["detail"]


async def test_asset_rejects_inline_data(wired: AsyncClient, make_user) -> None:
    owner, token = await _owner_token(wired, make_user, "asset_c")
    await _create(wired, owner, token, key="asset_c")
    bad = VALID_HTML.replace("r.length", "[1, 2, 3, 4, 5, 6]")
    resp = await wired.put(
        "/api/dashboards/asset_c/asset",
        json={"manifest": CONFIG, "html": bad},
        headers=_h(token),
    )
    assert resp.status_code == 400
    assert "数据常量" in resp.json()["detail"]


async def test_asset_rejects_sql_in_script(wired: AsyncClient, make_user) -> None:
    owner, token = await _owner_token(wired, make_user, "asset_d")
    await _create(wired, owner, token, key="asset_d")
    bad = VALID_HTML.replace("r.length", "'SELECT a FROM b'")
    resp = await wired.put(
        "/api/dashboards/asset_d/asset",
        json={"manifest": CONFIG, "html": bad},
        headers=_h(token),
    )
    assert resp.status_code == 400
    assert "SQL" in resp.json()["detail"]


async def test_asset_rejects_external_domain(wired: AsyncClient, make_user) -> None:
    owner, token = await _owner_token(wired, make_user, "asset_e")
    await _create(wired, owner, token, key="asset_e")
    bad = '<html><body><script src="https://cdn.example.com/e.js"></script></body></html>'
    resp = await wired.put(
        "/api/dashboards/asset_e/asset",
        json={"manifest": CONFIG, "html": bad},
        headers=_h(token),
    )
    assert resp.status_code == 400
    assert "外部域名" in resp.json()["detail"]


async def test_archive_hides_report_from_catalog(wired: AsyncClient, make_user) -> None:
    """归档 = 软删除：默认目录不再列出，其他人连详情也打不开。"""
    from app.core.security import create_access_token

    owner, token = await _owner_token(wired, make_user, "sales12")
    await _create(wired, owner, token, key="sales12")
    await wired.patch(
        "/api/dashboards/sales12/status", json={"status": "active"}, headers=_h(token)
    )
    granted = await wired.put(
        "/api/dashboards/sales12/visibility",
        json={"scope": "all", "targets": []},
        headers=_h(token),
    )
    assert granted.status_code == 200

    viewer = await make_user("viewer12", "viewer")
    viewer_token = create_access_token(viewer.id)
    listed = (await wired.get("/api/dashboards", headers=_h(viewer_token))).json()
    by_key = {item["report_key"]: item for item in listed}
    assert "sales12" in by_key
    # 目录卡片要显示负责人姓名，不能只有 id
    assert by_key["sales12"]["owner_name"] == owner.name

    archived = await wired.patch(
        "/api/dashboards/sales12/status", json={"status": "archived"}, headers=_h(token)
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"

    assert (await wired.get("/api/dashboards", headers=_h(viewer_token))).json() == []
    assert (
        await wired.get(
            "/api/dashboards", headers=_h(viewer_token), params={"include_archived": True}
        )
    ).json() == []
    assert (await wired.get("/api/dashboards", headers=_h(token))).json() == []
    own_archived = await wired.get(
        "/api/dashboards", headers=_h(token), params={"include_archived": True}
    )
    assert [d["report_key"] for d in own_archived.json()] == ["sales12"]
    assert (await wired.get("/api/dashboards/sales12", headers=_h(viewer_token))).status_code == 403


async def test_status_change_requires_owner(wired: AsyncClient, make_user) -> None:
    from app.core.security import create_access_token

    owner, token = await _owner_token(wired, make_user, "sales13")
    await _create(wired, owner, token, key="sales13")

    other = await make_user("author13b", "developer")
    resp = await wired.patch(
        "/api/dashboards/sales13/status",
        json={"status": "archived"},
        headers=_h(create_access_token(other.id)),
    )
    assert resp.status_code == 403

    viewer = await make_user("viewer13", "viewer")
    denied = await wired.patch(
        "/api/dashboards/sales13/status",
        json={"status": "archived"},
        headers=_h(create_access_token(viewer.id)),
    )
    assert denied.status_code == 403


async def test_relaunch_after_archive_and_reject_without_version(
    wired: AsyncClient, make_user, db_session
) -> None:
    """有已保存版本才能直接上架；从没保存过版本的新报表改 active 被拒。"""

    owner, token = await _owner_token(wired, make_user, "sales14")
    await _create(wired, owner, token, key="sales14")

    await wired.patch(
        "/api/dashboards/sales14/status", json={"status": "archived"}, headers=_h(token)
    )
    relaunch = await wired.patch(
        "/api/dashboards/sales14/status",
        json={"status": "active", "note": "重新上架"},
        headers=_h(token),
    )
    assert relaunch.status_code == 200
    assert relaunch.json()["status"] == "active"
    assert relaunch.json()["current_version"]["version"] == 1

    _, fresh_token = await _owner_token(wired, make_user, "sales15")
    await wired.post(
        "/api/dashboards",
        json={"report_key": "sales15", "name": "无版本"},
        headers=_h(fresh_token),
    )
    invalid = await wired.patch(
        "/api/dashboards/sales15/status", json={"status": "active"}, headers=_h(fresh_token)
    )
    assert invalid.status_code == 400
    assert "还没有保存版本" in invalid.json()["detail"]

    actions = (await db_session.scalars(select(AuditLog.action))).all()
    assert actions.count("dashboard.update_status") == 2


async def test_offline_hides_from_viewer_keeps_developer(wired: AsyncClient, make_user) -> None:
    """下线：业务用户目录/详情/资产全部隐身，开发者与作者仍能打开（指针保留）。"""
    from app.core.security import create_access_token

    owner, token = await _owner_token(wired, make_user, "sales16")
    await _create(wired, owner, token, key="sales16")
    await wired.patch(
        "/api/dashboards/sales16/status", json={"status": "active"}, headers=_h(token)
    )
    granted = await wired.put(
        "/api/dashboards/sales16/visibility",
        json={"scope": "all", "targets": []},
        headers=_h(token),
    )
    assert granted.status_code == 200

    off = await wired.patch(
        "/api/dashboards/sales16/status", json={"status": "offline"}, headers=_h(token)
    )
    assert off.status_code == 200
    assert off.json()["status"] == "offline"
    # 下线不拆指针：再上线就是原来那个版本
    assert off.json()["current_version"]["version"] == 1

    viewer = await make_user("viewer16", "viewer")
    viewer_token = create_access_token(viewer.id)
    assert (await wired.get("/api/dashboards", headers=_h(viewer_token))).json() == []
    assert (await wired.get("/api/dashboards/sales16", headers=_h(viewer_token))).status_code == 403
    assert (
        await wired.get("/api/dashboards/sales16/asset", headers=_h(viewer_token))
    ).status_code == 403

    peer = await make_user("author16b", "developer")
    peer_token = create_access_token(peer.id)
    listed = await wired.get("/api/dashboards", headers=_h(peer_token))
    assert [d["report_key"] for d in listed.json()] == ["sales16"]
    assert (await wired.get("/api/dashboards/sales16", headers=_h(peer_token))).status_code == 200

    relaunch = await wired.patch(
        "/api/dashboards/sales16/status", json={"status": "active"}, headers=_h(token)
    )
    assert relaunch.json()["status"] == "active"
    assert (await wired.get("/api/dashboards", headers=_h(viewer_token))).json() != []


async def test_offline_rejects_dashboard_without_saved_version(
    wired: AsyncClient, make_user
) -> None:
    """从没保存过版本的报表不能切上下线状态（没有可展示的内容）。"""
    owner, token = await _owner_token(wired, make_user, "sales17")
    await wired.post(
        "/api/dashboards",
        json={"report_key": "sales17", "name": "无版本"},
        headers=_h(token),
    )

    resp = await wired.patch(
        "/api/dashboards/sales17/status", json={"status": "offline"}, headers=_h(token)
    )
    assert resp.status_code == 400
    assert "还没有保存版本" in resp.json()["detail"]


async def test_offline_stops_serving_query_config(
    wired: AsyncClient, make_user, db_session
) -> None:
    """取数网关只认已上线报表：下线后不再回退本地文件，再上线即恢复。"""
    from app.services.dashboard_store import DashboardNotFoundError, PublishedDashboardStore

    owner, token = await _owner_token(wired, make_user, "sales18")
    await _create(wired, owner, token, key="sales18")
    await wired.patch(
        "/api/dashboards/sales18/status", json={"status": "active"}, headers=_h(token)
    )

    store = PublishedDashboardStore(db_session)
    assert (await store.load("sales18"))["name"] == "销售报表"

    await wired.patch(
        "/api/dashboards/sales18/status", json={"status": "offline"}, headers=_h(token)
    )
    with pytest.raises(DashboardNotFoundError):
        await store.load("sales18")

    await wired.patch(
        "/api/dashboards/sales18/status", json={"status": "active"}, headers=_h(token)
    )
    assert (await store.load("sales18"))["name"] == "销售报表"
