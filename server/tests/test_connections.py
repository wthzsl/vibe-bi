"""数据连接：管理 API（加密/默认/启停/测试）、连接解析、Oracle 方言编译与取数绑定。"""

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api import connections as connections_api
from app.api.query import get_dashboard_store
from app.core.security import create_access_token
from app.main import app
from app.models import DataAsset, DataConnection
from app.services import connections, data_assets
from app.services.connections import (
    ConnectionConfig,
    ConnectionConfigError,
    ConnectionDisabledError,
    ConnectionNotFoundError,
    decrypt_password,
    encrypt_password,
)
from app.services.dashboard_store import FileDashboardStore
from app.services.gateway import FakeGateway, _json_value, get_gateway
from app.services.validator import compile_query, prepare_live_sql


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(rows=[{"value": 1}])


@pytest.fixture()
def wired(client: AsyncClient, tmp_path, fake_gateway: FakeGateway):
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    app.dependency_overrides[get_dashboard_store] = lambda: FileDashboardStore(tmp_path)
    return client


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _admin_headers(make_user, name: str = "admin_conn") -> dict:
    admin = await make_user(name, "admin")
    return _h(create_access_token(admin.id))


def _oracle_payload(**overrides) -> dict:
    payload = {
        "name": "ora_hr",
        "type": "oracle",
        "host": "10.0.0.1",
        "database": "ORCLPDB1",
        "username": "readonly",
        "password": "s3cret",
    }
    payload.update(overrides)
    return payload


# ---------- 纯逻辑：加密 / 配置解析 / 方言编译 / Oracle 值序列化 ----------


def test_password_roundtrip_and_tamper() -> None:
    token = encrypt_password("s3cret")
    assert token != "s3cret"
    assert decrypt_password(token) == "s3cret"
    with pytest.raises(ConnectionConfigError):
        decrypt_password("not-a-valid-token")


def test_connection_config_dialect_and_schema() -> None:
    doris = ConnectionConfig(
        id=None,
        name="dw",
        type="doris",
        host="10.0.0.1",
        port=9030,
        database="dw",
        username="ro",
        password="",
    )
    assert doris.dialect == "mysql"
    assert doris.parse_dialect == "doris"
    assert doris.default_schema == "dw"

    oracle = ConnectionConfig(
        id=None,
        name="ora_hr",
        type="oracle",
        host="10.0.0.2",
        port=1521,
        database="ORCLPDB1",
        username="hr_ro",
        password="",
    )
    assert oracle.dialect == "oracle"
    assert oracle.parse_dialect == "oracle"
    assert oracle.default_schema == "HR_RO"


def test_legacy_doris_fallback_dialect() -> None:
    legacy = connections.legacy_doris_config()
    assert legacy.name == "doris"
    assert legacy.type == "doris"
    assert legacy.dialect == "mysql"


def test_oracle_compile_uses_fetch_first_and_numbered_binds() -> None:
    compiled = compile_query(
        "SELECT emp_id FROM hr.emp WHERE dept = {{dept}} AND {{row_filter:owner}}",
        {"dept": "D1"},
        [{"field": "owner", "source": "user.attribute.emp_no"}],
        {"emp_no": "E1,E2"},
        limit=100,
        dialect="oracle",
    )
    assert "owner IN (:1, :2)" in compiled.sql
    assert ":3" in compiled.sql
    assert compiled.sql.endswith("FETCH FIRST 100 ROWS ONLY")
    assert compiled.params == ("E1", "E2", "D1")


def test_oracle_compile_keeps_mysql_behavior_on_default_dialect() -> None:
    compiled = compile_query(
        "SELECT dept FROM ads.ads_sales WHERE dept = {{dept}}",
        {"dept": "D1"},
        None,
        {},
        limit=50,
    )
    assert compiled.sql.endswith("LIMIT 50")
    assert "dept = %s" in compiled.sql
    assert compiled.params == ("D1",)


def test_prepare_live_sql_oracle_limit_append_and_clamp() -> None:
    appended = prepare_live_sql("SELECT * FROM hr.emp", 200, "oracle")
    assert appended.endswith("FETCH FIRST 200 ROWS ONLY")

    clamped = prepare_live_sql("SELECT * FROM hr.emp FETCH FIRST 5000 ROWS ONLY", 200, "oracle")
    assert clamped.endswith("FETCH FIRST 200 ROWS ONLY")
    assert "5000" not in clamped

    kept = prepare_live_sql("SELECT * FROM hr.emp FETCH FIRST 10 ROWS ONLY", 200, "oracle")
    assert kept.endswith("FETCH FIRST 10 ROWS ONLY")


def test_oracle_json_value_conversion() -> None:
    assert _json_value(Decimal("1.50")) == 1.5
    assert _json_value(date(2026, 12, 21)) == "2026-12-21"
    assert _json_value(b"abc") == "abc"
    assert _json_value(b"\xff") == "ff"
    assert _json_value(3) == 3


# ---------- 管理 API：CRUD / 密码只写不读 / 默认切换 / 测试连接 ----------


async def test_admin_connection_crud_and_password_masking(
    wired: AsyncClient, make_user, db_session, monkeypatch
) -> None:
    admin_h = await _admin_headers(make_user)
    dev = await make_user("dev_conn", "developer")
    dev_h = _h(create_access_token(dev.id))

    assert (await wired.get("/api/admin/connections", headers=dev_h)).status_code == 403

    bad = await wired.post(
        "/api/admin/connections", json=_oracle_payload(name="Bad-Name"), headers=admin_h
    )
    assert bad.status_code == 400

    created = await wired.post("/api/admin/connections", json=_oracle_payload(), headers=admin_h)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "ora_hr"
    assert body["type"] == "oracle"
    assert body["port"] == 1521
    assert body["has_password"] is True
    assert "password" not in body
    assert "password_encrypted" not in body

    row = await connections.get_connection(db_session, "ora_hr")
    assert row is not None
    assert row.password_encrypted != "s3cret"
    assert decrypt_password(row.password_encrypted) == "s3cret"

    # 重名拒绝
    dup = await wired.post("/api/admin/connections", json=_oracle_payload(), headers=admin_h)
    assert dup.status_code == 409

    # 默认连接切换：新建默认时旧的默认被清掉
    doris = await wired.post(
        "/api/admin/connections",
        json={
            "name": "doris_main",
            "type": "doris",
            "host": "10.0.0.3",
            "database": "dw",
            "username": "ro",
            "is_default": True,
        },
        headers=admin_h,
    )
    assert doris.status_code == 201
    assert doris.json()["port"] == 9030
    second = await wired.post(
        "/api/admin/connections",
        json=_oracle_payload(name="ora_bi", is_default=True),
        headers=admin_h,
    )
    assert second.status_code == 201

    listed = (await wired.get("/api/admin/connections", headers=admin_h)).json()
    defaults = [item["name"] for item in listed["items"] if item["is_default"]]
    assert defaults == ["ora_bi"]
    assert listed["items"][0]["name"] == "ora_bi"

    # 更新：密码留空不改，填写才换密文
    old_encrypted = row.password_encrypted
    updated = await wired.put(
        f"/api/admin/connections/{body['id']}",
        json={"host": "10.0.0.9", "password": ""},
        headers=admin_h,
    )
    assert updated.status_code == 200
    assert updated.json()["host"] == "10.0.0.9"
    await db_session.refresh(row)
    assert row.password_encrypted == old_encrypted

    changed = await wired.put(
        f"/api/admin/connections/{body['id']}",
        json={"password": "n3wpw"},
        headers=admin_h,
    )
    assert changed.status_code == 200
    assert changed.json()["has_password"] is True
    await db_session.refresh(row)
    assert row.password_encrypted != old_encrypted
    assert decrypt_password(row.password_encrypted) == "n3wpw"

    # 测试连接：成功 / 解密失败 / 超时都返回 ok=false 而不是 500
    pings: list[str] = []

    async def ok_ping(config: ConnectionConfig, timeout: float = 5.0) -> None:
        pings.append(config.name)

    monkeypatch.setattr(connections_api, "ping_connection", ok_ping)
    ok_resp = await wired.post(f"/api/admin/connections/{body['id']}/test", headers=admin_h)
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"ok": True, "message": "连接成功"}
    assert pings == ["ora_hr"]

    async def bad_ping(config: ConnectionConfig, timeout: float = 5.0) -> None:
        raise ConnectionConfigError("密码无法解密")

    monkeypatch.setattr(connections_api, "ping_connection", bad_ping)
    bad_resp = await wired.post(f"/api/admin/connections/{body['id']}/test", headers=admin_h)
    assert bad_resp.status_code == 200
    assert bad_resp.json()["ok"] is False
    assert "无法解密" in bad_resp.json()["message"]

    async def slow_ping(config: ConnectionConfig, timeout: float = 5.0) -> None:
        raise TimeoutError

    monkeypatch.setattr(connections_api, "ping_connection", slow_ping)
    slow_resp = await wired.post(f"/api/admin/connections/{body['id']}/test", headers=admin_h)
    assert slow_resp.json()["ok"] is False
    assert "超时" in slow_resp.json()["message"]

    # 默认连接不能删；非默认可删
    default_row = await connections.get_connection(db_session, "ora_bi")
    assert (
        await wired.delete(f"/api/admin/connections/{default_row.id}", headers=admin_h)
    ).status_code == 400
    assert (
        await wired.delete(f"/api/admin/connections/{body['id']}", headers=admin_h)
    ).status_code == 204
    assert await connections.get_connection(db_session, "ora_hr") is None


async def test_connection_probe_unsaved_and_saved_password(
    wired: AsyncClient, make_user, monkeypatch
) -> None:
    admin_h = await _admin_headers(make_user, "admin_probe")
    dev = await make_user("dev_probe", "developer")
    dev_h = _h(create_access_token(dev.id))

    probe_body = {
        "type": "oracle",
        "host": "10.0.0.2",
        "database": "ORCLPDB1",
        "username": "ro",
        "password": "fresh",
    }
    assert (
        await wired.post("/api/admin/connections/probe", json=probe_body, headers=dev_h)
    ).status_code == 403
    assert (
        await wired.post(
            "/api/admin/connections/probe",
            json={"type": "oracle", "host": "10.0.0.2"},
            headers=admin_h,
        )
    ).status_code == 422

    seen: list[ConnectionConfig] = []

    async def ok_ping(config: ConnectionConfig, timeout: float = 5.0) -> None:
        seen.append(config)

    monkeypatch.setattr(connections_api, "ping_connection", ok_ping)

    # 新建表单：未保存，直接用表单里的密码与默认端口
    resp = await wired.post("/api/admin/connections/probe", json=probe_body, headers=admin_h)
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "message": "连接成功"}
    assert seen[-1].type == "oracle"
    assert seen[-1].port == 1521
    assert seen[-1].password == "fresh"

    # 编辑表单：密码留空，复用库里已保存的密码，其余用表单当前值
    created = (
        await wired.post("/api/admin/connections", json=_oracle_payload(), headers=admin_h)
    ).json()
    resp = await wired.post(
        "/api/admin/connections/probe",
        json={
            "connection_id": created["id"],
            "type": "oracle",
            "host": "10.0.0.9",
            "port": 1522,
            "database": "ORCL2",
            "username": "ro2",
        },
        headers=admin_h,
    )
    assert resp.json()["ok"] is True
    assert seen[-1].host == "10.0.0.9"
    assert seen[-1].port == 1522
    assert seen[-1].database == "ORCL2"
    assert seen[-1].username == "ro2"
    assert seen[-1].password == "s3cret"


async def test_connection_update_fields_and_audit(wired: AsyncClient, make_user) -> None:
    admin_h = await _admin_headers(make_user, "admin_conn2")
    created = (
        await wired.post("/api/admin/connections", json=_oracle_payload(), headers=admin_h)
    ).json()
    resp = await wired.put(
        f"/api/admin/connections/{created['id']}",
        json={"port": 1522, "database": "ORCL2", "username": "ro2", "enabled": False},
        headers=admin_h,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["port"] == 1522
    assert body["database"] == "ORCL2"
    assert body["username"] == "ro2"
    assert body["enabled"] is False


# ---------- 连接解析：别名/停用/缺失/默认 ----------


async def test_resolve_connection_rules(db_session) -> None:
    # 表里还没有记录 → 回退环境变量 Doris
    legacy = await connections.resolve(db_session, None)
    assert legacy.name == "doris" and legacy.type == "doris"

    with pytest.raises(ConnectionNotFoundError):
        await connections.resolve(db_session, "missing")

    db_session.add_all(
        [
            DataConnection(
                name="ora_hr",
                type="oracle",
                host="10.0.0.1",
                port=1521,
                database="ORCLPDB1",
                username="readonly",
                password_encrypted=encrypt_password("pw"),
                is_default=False,
                enabled=True,
            ),
            DataConnection(
                name="ora_off",
                type="oracle",
                host="10.0.0.2",
                port=1521,
                database="ORCLPDB1",
                username="readonly",
                password_encrypted=encrypt_password("pw"),
                is_default=False,
                enabled=False,
            ),
        ]
    )
    await db_session.commit()

    named = await connections.resolve(db_session, "ora_hr")
    assert named.name == "ora_hr" and named.password == "pw"
    assert named.dialect == "oracle"

    with pytest.raises(ConnectionDisabledError):
        await connections.resolve(db_session, "ora_off")

    # 没有默认连接时，不传连接名仍回退环境变量 Doris
    fallback = await connections.resolve(db_session, None)
    assert fallback.name == "doris"

    # 设置默认连接后，不传连接名取默认
    ora = await connections.get_connection(db_session, "ora_hr")
    ora.is_default = True
    await db_session.commit()
    default = await connections.resolve(db_session, None)
    assert default.name == "ora_hr"


# ---------- 开发通道：connection 参数 → 方言改写 + 网关绑定 ----------


async def test_dev_connections_query_and_metadata_with_connection(
    wired: AsyncClient, make_user, fake_gateway: FakeGateway
) -> None:
    admin_h = await _admin_headers(make_user, "admin_dev")
    created = (
        await wired.post("/api/admin/connections", json=_oracle_payload(), headers=admin_h)
    ).json()

    conns = await wired.get("/api/dev/connections", headers=admin_h)
    assert conns.status_code == 200
    items = {item["name"]: item for item in conns.json()["connections"]}
    assert items["ora_hr"]["type"] == "oracle"
    assert items["ora_hr"]["is_default"] is False

    resp = await wired.post(
        "/api/dev/query",
        json={"sql": "SELECT * FROM hr.emp", "limit": 50, "connection": "ora_hr"},
        headers=admin_h,
    )
    assert resp.status_code == 200, resp.text
    sql, params = fake_gateway.calls[-1]
    assert sql.endswith("FETCH FIRST 50 ROWS ONLY")
    assert params == ()
    assert fake_gateway.connections[-1] == "ora_hr"

    missing = await wired.post(
        "/api/dev/query",
        json={"sql": "SELECT 1", "connection": "missing"},
        headers=admin_h,
    )
    assert missing.status_code == 400
    assert "数据连接不存在" in missing.json()["detail"]

    tables = await wired.get("/api/dev/tables?connection=ora_hr", headers=admin_h)
    assert tables.status_code == 200
    assert tables.json()["connection"] == "ora_hr"
    tables_sql, _ = fake_gateway.calls[-1]
    assert "all_tab_comments" in tables_sql
    assert fake_gateway.connections[-1] == "ora_hr"

    columns = await wired.get("/api/dev/tables/HR.EMP/columns?connection=ora_hr", headers=admin_h)
    assert columns.status_code == 200
    columns_sql, columns_params = fake_gateway.calls[-1]
    assert "all_tab_columns" in columns_sql
    assert columns_params == ("HR", "EMP")

    await wired.put(
        f"/api/admin/connections/{created['id']}", json={"enabled": False}, headers=admin_h
    )
    disabled = await wired.post(
        "/api/dev/query",
        json={"sql": "SELECT 1", "connection": "ora_hr"},
        headers=admin_h,
    )
    assert disabled.status_code == 400
    assert "已停用" in disabled.json()["detail"]


async def test_dev_connections_lists_legacy_default_when_table_empty(
    wired: AsyncClient, make_user
) -> None:
    admin_h = await _admin_headers(make_user, "admin_dev2")
    resp = await wired.get("/api/dev/connections", headers=admin_h)
    assert resp.status_code == 200
    items = resp.json()["connections"]
    assert items == [
        {
            "name": "doris",
            "type": "doris",
            "database": connections.legacy_doris_config().database,
            "is_default": True,
        }
    ]


# ---------- 报表取数：SQL 绑定连接名，按连接方言编译并通过网关取数 ----------


async def test_report_query_uses_bound_connection_dialect(
    wired: AsyncClient, make_user, fake_gateway: FakeGateway, db_session
) -> None:
    # 查询接口读库内已保存版本，去掉文件兜底桩
    app.dependency_overrides.pop(get_dashboard_store, None)
    admin_h = await _admin_headers(make_user, "admin_report")
    await wired.post("/api/admin/connections", json=_oracle_payload(), headers=admin_h)

    config = {
        "name": "Oracle示例报表",
        "models": ["hr.emp"],
        "queries": {
            "q1": {
                "sql": "SELECT emp_id FROM hr.emp WHERE dept = {{dept}}",
                "params": ["dept"],
                "connection": "ora_hr",
                "cache_ttl": 0,
            }
        },
    }
    created = await wired.post(
        "/api/dashboards",
        json={"report_key": "ora_report", "name": "Oracle示例报表", "config": config},
        headers=admin_h,
    )
    assert created.status_code == 201, created.text

    resp = await wired.post(
        "/api/query",
        json={"report_id": "ora_report", "query_id": "q1", "params": {"dept": "D1"}},
        headers=admin_h,
    )
    assert resp.status_code == 200, resp.text
    sql, params = fake_gateway.calls[-1]
    assert "dept = :1" in sql
    assert sql.endswith("FETCH FIRST 5000 ROWS ONLY")
    assert params == ("D1",)
    assert fake_gateway.connections[-1] == "ora_hr"


async def test_dashboard_rejects_missing_connection(wired: AsyncClient, make_user) -> None:
    admin_h = await _admin_headers(make_user, "admin_badconn")
    config = {
        "name": "缺连接报表",
        "models": ["hr.emp"],
        "queries": {"q1": {"sql": "SELECT emp_id FROM hr.emp", "params": [], "connection": "nope"}},
    }
    resp = await wired.post(
        "/api/dashboards",
        json={"report_key": "bad_conn", "name": "缺连接报表", "config": config},
        headers=admin_h,
    )
    assert resp.status_code == 400
    assert "数据连接不存在" in resp.json()["detail"]


# ---------- 数据资产按连接隔离 ----------


async def test_data_assets_scoped_by_connection_name(db_session) -> None:
    db_session.add_all(
        [
            DataAsset(
                datasource="doris",
                database_name="hr",
                table_name="emp",
                comment="示例表",
                tags='["FIN"]',
            ),
            DataAsset(
                datasource="ora_hr",
                database_name="hr",
                table_name="emp",
                comment="示例表",
                tags='["SEC"]',
            ),
        ]
    )
    await db_session.commit()

    ora = await data_assets.fetch_assets(db_session, [("hr", "emp")], connection_name="ora_hr")
    assert ora[("hr", "emp")].tags == '["SEC"]'

    doris = await data_assets.fetch_assets(db_session, [("hr", "emp")], connection_name="doris")
    assert doris[("hr", "emp")].tags == '["FIN"]'

    row = await db_session.scalar(select(DataAsset).where(DataAsset.datasource == "ora_hr"))
    assert row is not None
