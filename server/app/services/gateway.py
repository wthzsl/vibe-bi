"""查询执行器：按数据连接分发的多源网关（Doris: aiomysql / Oracle: python-oracledb thin）。

- 连接池：每个连接名一个后端实例，懒加载；配置变更（指纹变化）后重建并关闭旧池
- 并发：每个后端 asyncio.Semaphore 限制同时执行查询数
- 超时：单查询超时熔断
- Oracle 返回值转 JSON 可序列化（Decimal / 日期 / 二进制）
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from datetime import date, datetime, time
from decimal import Decimal
from typing import Protocol

from app.core.config import get_settings
from app.services.connections import ConnectionConfig, legacy_doris_config


class QueryExecutor(Protocol):
    async def execute(
        self,
        sql: str,
        params: tuple,
        connection: ConnectionConfig | None = None,
        timeout: float | None = None,
    ) -> tuple[list[str], list[dict]]: ...

    def stream(
        self,
        sql: str,
        params: tuple,
        batch_size: int = 2000,
        timeout: float | None = None,
        connection: ConnectionConfig | None = None,
    ) -> AsyncIterator[tuple[list[str], list[dict]]]:
        """分批产出 (columns, rows)；结果为空时仍产出一批空行，保证调用方能拿到列名。"""
        ...


def _json_value(value: object) -> object:
    """Oracle 驱动返回的 Decimal/日期/二进制转成可 JSON 序列化的值。"""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.hex()
    return value


def _json_row(row: dict) -> dict:
    return {key: _json_value(value) for key, value in row.items()}


class DorisBackend:
    """Doris 只读执行器（MySQL 协议）。

    - 连接池：懒加载，多 FE 地址按首个可用（主备由连接失败异常暴露后人工切换）
    - 并发：asyncio.Semaphore 限制同时执行查询数
    - 超时：单查询超时熔断
    """

    def __init__(self, config: ConnectionConfig) -> None:
        self._config = config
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

            config = self._config
            host = config.host.split(",")[0].strip()
            self._pool = await aiomysql.create_pool(
                host=host,
                port=config.port,
                user=config.username,
                password=config.password,
                db=config.database or None,
                charset="utf8mb4",
                minsize=1,
                maxsize=10,
                autocommit=True,
            )
        return self._pool

    async def execute(
        self, sql: str, params: tuple, timeout: float | None = None
    ) -> tuple[list[str], list[dict]]:
        pool = await self._ensure_pool()
        limit_seconds = timeout or self._timeout
        async with self._semaphore, pool.acquire() as conn, conn.cursor() as cur:
            # aiomysql 会用 % 做参数插值；无参数时传 None，
            # 否则 SQL 里的字面 %（如 like 'A%'）会被当成格式符报错
            await asyncio.wait_for(cur.execute(sql, params or None), timeout=limit_seconds)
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


def _oracle_dsn(config: ConnectionConfig) -> str:
    return f"{config.host}:{config.port}/{config.database}"


class OracleBackend:
    """Oracle 只读执行器（python-oracledb thin 模式，免装 Instant Client）。"""

    def __init__(self, config: ConnectionConfig) -> None:
        self._config = config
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
            import oracledb

            # LOB 直接取成 str/bytes，避免逐条异步读 LOB 的额外开销
            oracledb.defaults.fetch_lobs = False
            config = self._config
            self._pool = oracledb.create_pool_async(
                user=config.username,
                password=config.password,
                dsn=_oracle_dsn(config),
                min=1,
                max=10,
            )
        return self._pool

    async def _begin_read_only(self, cur, timeout: float) -> None:
        # 显式只读事务：生产连的是只读备库，同时在事务层兜底禁止查询链路写操作；主库同样支持
        await asyncio.wait_for(cur.execute("SET TRANSACTION READ ONLY"), timeout=timeout)

    async def _end_read_only(self, conn) -> None:
        # 归还连接前结束只读事务，否则下次 SET TRANSACTION 报 ORA-01453
        with contextlib.suppress(Exception):
            await conn.rollback()

    async def execute(
        self, sql: str, params: tuple, timeout: float | None = None
    ) -> tuple[list[str], list[dict]]:
        pool = await self._ensure_pool()
        limit_seconds = timeout or self._timeout
        async with self._semaphore, pool.acquire() as conn:
            try:
                async with conn.cursor() as cur:
                    await self._begin_read_only(cur, limit_seconds)
                    await asyncio.wait_for(cur.execute(sql, params or None), timeout=limit_seconds)
                    rows = await cur.fetchall()
                    columns = [d[0] for d in cur.description] if cur.description else []
                    return columns, [
                        _json_row(dict(zip(columns, row, strict=False))) for row in rows
                    ]
            finally:
                await self._end_read_only(conn)

    async def stream(
        self, sql: str, params: tuple, batch_size: int = 2000, timeout: float | None = None
    ) -> AsyncIterator[tuple[list[str], list[dict]]]:
        pool = await self._ensure_pool()
        limit_seconds = timeout or self._timeout
        async with self._semaphore, pool.acquire() as conn:
            try:
                async with conn.cursor() as cur:
                    await self._begin_read_only(cur, limit_seconds)
                    await asyncio.wait_for(cur.execute(sql, params or None), timeout=limit_seconds)
                    columns = [d[0] for d in cur.description] if cur.description else []
                    yielded = False
                    while True:
                        rows = await asyncio.wait_for(
                            cur.fetchmany(batch_size), timeout=limit_seconds
                        )
                        if not rows:
                            if not yielded:
                                yield columns, []
                            break
                        yielded = True
                        yield (
                            columns,
                            [_json_row(dict(zip(columns, row, strict=False))) for row in rows],
                        )
            finally:
                await self._end_read_only(conn)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None


_Backend = DorisBackend | OracleBackend


class ConnectionGateway:
    """多数据连接网关：按连接名缓存后端，配置变化自动重建。"""

    def __init__(self) -> None:
        self._backends: dict[str, tuple[tuple, _Backend]] = {}
        self._lock = asyncio.Lock()

    async def _backend(self, connection: ConnectionConfig | None) -> _Backend:
        config = connection or legacy_doris_config()
        fingerprint = (
            config.type,
            config.host,
            config.port,
            config.database,
            config.username,
            config.password,
        )
        entry = self._backends.get(config.name)
        if entry is not None and entry[0] == fingerprint:
            return entry[1]
        async with self._lock:
            entry = self._backends.get(config.name)
            if entry is not None and entry[0] == fingerprint:
                return entry[1]
            backend: _Backend = (
                DorisBackend(config) if config.type == "doris" else OracleBackend(config)
            )
            self._backends[config.name] = (fingerprint, backend)
            if entry is not None:
                await entry[1].close()
            return backend

    async def execute(
        self,
        sql: str,
        params: tuple,
        connection: ConnectionConfig | None = None,
        timeout: float | None = None,
    ) -> tuple[list[str], list[dict]]:
        backend = await self._backend(connection)
        return await backend.execute(sql, params, timeout=timeout)

    async def stream(
        self,
        sql: str,
        params: tuple,
        batch_size: int = 2000,
        timeout: float | None = None,
        connection: ConnectionConfig | None = None,
    ) -> AsyncIterator[tuple[list[str], list[dict]]]:
        backend = await self._backend(connection)
        async for batch in backend.stream(sql, params, batch_size=batch_size, timeout=timeout):
            yield batch

    async def invalidate(self, name: str) -> None:
        """连接被删除后释放其连接池。"""
        async with self._lock:
            entry = self._backends.pop(name, None)
        if entry is not None:
            await entry[1].close()

    async def close(self) -> None:
        for name in list(self._backends):
            await self.invalidate(name)


async def ping_connection(config: ConnectionConfig, timeout: float = 5.0) -> None:
    """试连一条连接并执行探活查询；失败直接抛异常，由调用方转成界面消息。"""
    if config.type == "oracle":
        import oracledb

        conn = await asyncio.wait_for(
            oracledb.connect_async(
                user=config.username, password=config.password, dsn=_oracle_dsn(config)
            ),
            timeout=timeout,
        )
        try:
            async with conn.cursor() as cur:
                await asyncio.wait_for(cur.execute("SELECT 1 FROM DUAL"), timeout=timeout)
                await cur.fetchone()
        finally:
            await conn.close()
        return

    import aiomysql

    host = config.host.split(",")[0].strip()
    conn = await asyncio.wait_for(
        aiomysql.connect(
            host=host,
            port=config.port,
            user=config.username,
            password=config.password,
            db=config.database or None,
            connect_timeout=timeout,
        ),
        timeout=timeout,
    )
    try:
        async with conn.cursor() as cur:
            await asyncio.wait_for(cur.execute("SELECT 1"), timeout=timeout)
            await cur.fetchone()
    finally:
        conn.close()


class FakeGateway:
    """测试用执行器：记录调用并返回固定行。"""

    def __init__(self, rows: list[dict] | None = None, columns: list[str] | None = None) -> None:
        self.rows = rows if rows is not None else [{"value": 1}]
        self.columns = columns or list(self.rows[0].keys())
        self.calls: list[tuple[str, tuple]] = []
        self.connections: list[str | None] = []
        self.timeouts: list[float | None] = []
        self.stream_timeouts: list[float | None] = []

    async def execute(
        self,
        sql: str,
        params: tuple,
        connection: ConnectionConfig | None = None,
        timeout: float | None = None,
    ) -> tuple[list[str], list[dict]]:
        self.calls.append((sql, params))
        self.connections.append(connection.name if connection else None)
        self.timeouts.append(timeout)
        return self.columns, self.rows

    async def stream(
        self,
        sql: str,
        params: tuple,
        batch_size: int = 2000,
        timeout: float | None = None,
        connection: ConnectionConfig | None = None,
    ) -> AsyncIterator[tuple[list[str], list[dict]]]:
        self.calls.append((sql, params))
        self.connections.append(connection.name if connection else None)
        self.stream_timeouts.append(timeout)
        size = max(1, batch_size)
        for start in range(0, len(self.rows), size):
            yield self.columns, self.rows[start : start + size]
        if not self.rows:
            yield self.columns, []


_gateway: ConnectionGateway | None = None


def get_gateway() -> QueryExecutor:
    global _gateway
    if _gateway is None:
        _gateway = ConnectionGateway()
    return _gateway
