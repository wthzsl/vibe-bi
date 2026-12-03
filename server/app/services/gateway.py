"""查询执行器：真实 Doris 网关（aiomysql 连接池 + 并发信号量 + 超时）与可测试协议。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Protocol

from app.core.config import get_settings


class QueryExecutor(Protocol):
    async def execute(self, sql: str, params: tuple) -> tuple[list[str], list[dict]]: ...

    def stream(
        self, sql: str, params: tuple, batch_size: int = 2000, timeout: float | None = None
    ) -> AsyncIterator[tuple[list[str], list[dict]]]:
        """分批产出 (columns, rows)；结果为空时仍产出一批空行，保证调用方能拿到列名。"""
        ...


class DorisGateway:
    """Doris 只读执行器。

    - 连接池：懒加载，多 FE 地址按首个可用（主备由连接失败异常暴露后人工切换）
    - 并发：asyncio.Semaphore 限制同时执行查询数
    - 超时：单查询超时熔断
    """

    def __init__(self) -> None:
        self._pool = None
        self._lock = asyncio.Lock()
        settings = get_settings()
        self._semaphore = asyncio.Semaphore(settings.query_max_concurrency)
        self._timeout = settings.query_timeout_seconds

    async def _ensure_pool(self):
        if self._pool is not None:
            return self._pool
        async with self._lock:
            if self._pool is not None:
                return self._pool
            import aiomysql

            settings = get_settings()
            host = settings.doris_hosts.split(",")[0].strip()
            self._pool = await aiomysql.create_pool(
                host=host,
                port=settings.doris_port,
                user=settings.doris_user,
                password=settings.doris_password,
                db=settings.doris_database,
                charset="utf8mb4",
                minsize=1,
                maxsize=10,
                autocommit=True,
            )
        return self._pool

    async def execute(self, sql: str, params: tuple) -> tuple[list[str], list[dict]]:
        pool = await self._ensure_pool()
        async with self._semaphore, pool.acquire() as conn, conn.cursor() as cur:
            # aiomysql 会用 % 做参数插值；无参数时传 None，
            # 否则 SQL 里的字面 %（如 like 'A%'）会被当成格式符报错
            await asyncio.wait_for(cur.execute(sql, params or None), timeout=self._timeout)
            rows = await cur.fetchall()
            columns = [d[0] for d in cur.description] if cur.description else []
            return columns, [dict(zip(columns, row, strict=False)) for row in rows]

    async def stream(
        self, sql: str, params: tuple, batch_size: int = 2000, timeout: float | None = None
    ) -> AsyncIterator[tuple[list[str], list[dict]]]:
        """流式执行：SSCursor（服务端游标）+ fetchmany，不在内存里堆全量结果。

        连接在整个迭代期间独占（含并发信号量），迭代结束/中断时归还。
        """
        import aiomysql

        pool = await self._ensure_pool()
        limit_seconds = timeout or self._timeout
        async with self._semaphore, pool.acquire() as conn:
            cur = await conn.cursor(aiomysql.SSCursor)
            drained = False
            try:
                await asyncio.wait_for(cur.execute(sql, params or None), timeout=limit_seconds)
                columns = [d[0] for d in cur.description] if cur.description else []
                yielded = False
                while True:
                    rows = await asyncio.wait_for(cur.fetchmany(batch_size), timeout=limit_seconds)
                    if not rows:
                        drained = True
                        if not yielded:
                            yield columns, []
                        break
                    yielded = True
                    yield columns, [dict(zip(columns, row, strict=False)) for row in rows]
            finally:
                await cur.close()
                if not drained:
                    # 客户端中断/异常时结果集没读完，连接不能再回池（协议会错位）
                    conn.close()

    async def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None


class FakeGateway:
    """测试用执行器：记录调用并返回固定行。"""

    def __init__(self, rows: list[dict] | None = None, columns: list[str] | None = None) -> None:
        self.rows = rows if rows is not None else [{"value": 1}]
        self.columns = columns or list(self.rows[0].keys())
        self.calls: list[tuple[str, tuple]] = []

    async def execute(self, sql: str, params: tuple) -> tuple[list[str], list[dict]]:
        self.calls.append((sql, params))
        return self.columns, self.rows

    async def stream(
        self, sql: str, params: tuple, batch_size: int = 2000, timeout: float | None = None
    ) -> AsyncIterator[tuple[list[str], list[dict]]]:
        self.calls.append((sql, params))
        size = max(1, batch_size)
        for start in range(0, len(self.rows), size):
            yield self.columns, self.rows[start : start + size]
        if not self.rows:
            yield self.columns, []


_gateway: DorisGateway | None = None


def get_gateway() -> QueryExecutor:
    global _gateway
    if _gateway is None:
        _gateway = DorisGateway()
    return _gateway
