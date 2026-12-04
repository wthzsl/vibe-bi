"""测试夹具：内存 SQLite + 独立 session + HTTP 客户端 + 用户工厂。"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.db import get_db
from app.core.passwords import hash_password
from app.main import app
from app.models import Base, Role, User, UserRole

DEFAULT_ROLES = [
    ("viewer", "业务用户"),
    ("developer", "报表工程师"),
    ("admin", "平台管理员"),
]


@pytest.fixture()
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        for code, name in DEFAULT_ROLES:
            session.add(Role(code=code, name=name))
        await session.commit()
        yield session

    await engine.dispose()


@pytest.fixture()
async def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides.clear()


@pytest.fixture()
def make_user(db_session: AsyncSession):
    """工厂：创建指定角色的用户（模拟已建档用户），默认密码 pass1234。"""

    async def _make(username: str, role_code: str = "viewer", password: str = "pass1234") -> User:
        user = User(
            external_id=f"mock:{username}",
            name=username,
            password_hash=hash_password(password),
        )
        db_session.add(user)
        await db_session.flush()
        role = await db_session.scalar(select(Role).where(Role.code == role_code))
        db_session.add(UserRole(user_id=user.id, role_id=role.id))
        await db_session.commit()
        return user

    return _make


@pytest.fixture()
def auth_headers():
    """工厂：直接签发 token 生成请求头。"""

    def _headers(token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    return _headers
