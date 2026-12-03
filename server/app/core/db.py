"""数据库会话：开发期 SQLite（aiosqlite），生产切 MySQL（aiomysql），由 DATABASE_URL 控制。"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

_settings = get_settings()

engine = create_async_engine(_settings.database_url, echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：每请求一个会话，用完自动关闭。"""
    async with SessionLocal() as session:
        yield session
