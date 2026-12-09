"""M2 验收：账号密码登录、当前用户、token 校验。"""

from httpx import AsyncClient

from app.core.security import create_access_token


async def test_login_with_password(client: AsyncClient, make_user) -> None:
    await make_user("zhangsan", "viewer", password="secret123")

    resp = await client.post(
        "/api/auth/login", json={"employee_id": "zhangsan", "password": "secret123"}
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]

    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    body = me.json()
    assert body["name"] == "zhangsan"
    assert body["roles"] == ["viewer"]


async def test_login_wrong_password_rejected(client: AsyncClient, make_user) -> None:
    await make_user("lisi", "viewer", password="secret123")
    resp = await client.post(
        "/api/auth/login", json={"employee_id": "lisi", "password": "wrong-pass"}
    )
    assert resp.status_code == 401


async def test_login_unknown_user_rejected(client: AsyncClient) -> None:
    """不再自动注册：未建号用户无法登录。"""
    resp = await client.post(
        "/api/auth/login", json={"employee_id": "nobody", "password": "secret123"}
    )
    assert resp.status_code == 401


async def test_login_user_without_password_rejected(client: AsyncClient, db_session) -> None:
    from app.models import User

    db_session.add(User(external_id="mock:nopass", name="nopass"))
    await db_session.commit()
    resp = await client.post(
        "/api/auth/login", json={"employee_id": "nopass", "password": "secret123"}
    )
    assert resp.status_code == 401


async def test_login_twice_reuses_same_user(client: AsyncClient, make_user) -> None:
    await make_user("wangwu", "viewer", password="secret123")
    payload = {"employee_id": "wangwu", "password": "secret123"}
    t1 = (await client.post("/api/auth/login", json=payload)).json()["access_token"]
    t2 = (await client.post("/api/auth/login", json=payload)).json()["access_token"]

    me1 = (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {t1}"})).json()
    me2 = (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {t2}"})).json()
    assert me1["id"] == me2["id"]


async def test_me_requires_token(client: AsyncClient) -> None:
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401


async def test_invalid_token_rejected(client: AsyncClient) -> None:
    resp = await client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert resp.status_code == 401


async def test_expired_token_rejected(client: AsyncClient, make_user) -> None:
    user = await make_user("expired_user", "viewer")
    expired = create_access_token(user.id, expires_minutes=-1)
    resp = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401
