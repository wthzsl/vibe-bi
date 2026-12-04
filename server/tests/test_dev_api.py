"""开发通道验收：元数据浏览、裸 SQL 试跑、护栏与权限。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token
from app.main import app
from app.models import AuditLog
from app.services.gateway import FakeGateway, get_gateway
from app.services.tokens import issue_token


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(
        rows=[
            {
                "table_schema": "dwd",
                "table_name": "example_orders",
                "table_comment": "示例表",
            }
        ]
    )


@pytest.fixture()
def wired(client: AsyncClient, fake_gateway: FakeGateway):
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    return client


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_list_tables_for_developer(wired: AsyncClient, make_user) -> None:
    dev = await make_user("dev_lister", "developer")
    resp = await wired.get("/api/dev/tables", headers=_h(create_access_token(dev.id)))
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["tables"][0]["table"] == "example_orders"


async def test_viewer_forbidden(wired: AsyncClient, make_user) -> None:
    viewer = await make_user("viewer_dev", "viewer")
    resp = await wired.get("/api/dev/tables", headers=_h(create_access_token(viewer.id)))
    assert resp.status_code == 403


async def test_describe_requires_schema(wired: AsyncClient, make_user) -> None:
    dev = await make_user("dev_desc", "developer")
    resp = await wired.get(
        "/api/dev/tables/example_orders/columns", headers=_h(create_access_token(dev.id))
    )
    assert resp.status_code == 400
    assert "库名.表名" in resp.json()["detail"]


async def test_run_query_limits_and_audits(
    wired: AsyncClient, fake_gateway: FakeGateway, make_user, db_session
) -> None:
    dev = await make_user("dev_runner", "developer")
    resp = await wired.post(
        "/api/dev/query",
        json={"sql": "SELECT 1 AS x", "limit": 50},
        headers=_h(create_access_token(dev.id)),
    )
    assert resp.status_code == 200
    assert resp.json()["row_count"] == 1
    assert fake_gateway.calls[-1][0].endswith("LIMIT 50")

    row = await db_session.scalar(select(AuditLog).where(AuditLog.action == "dev.query"))
    assert row is not None
    assert row.user_id == dev.id


async def test_run_query_blocks_dml(wired: AsyncClient, make_user) -> None:
    dev = await make_user("dev_dml", "developer")
    resp = await wired.post(
        "/api/dev/query",
        json={"sql": "DELETE FROM dwd.example_orders"},
        headers=_h(create_access_token(dev.id)),
    )
    assert resp.status_code == 400


async def test_token_inherits_role_for_dev(wired: AsyncClient, make_user, db_session) -> None:
    """令牌不带独立 scope：开发者令牌能查元数据，查看者令牌不行。"""
    dev = await make_user("dev_token_user", "developer")
    _, dev_plain = await issue_token(db_session, user_id=dev.id, name="dev-token", expires_days=30)
    ok = await wired.get("/api/dev/tables", headers=_h(dev_plain))
    assert ok.status_code == 200

    viewer = await make_user("viewer_token_user", "viewer")
    _, viewer_plain = await issue_token(
        db_session, user_id=viewer.id, name="viewer-token", expires_days=30
    )
    forbidden = await wired.get("/api/dev/tables", headers=_h(viewer_plain))
    assert forbidden.status_code == 403
