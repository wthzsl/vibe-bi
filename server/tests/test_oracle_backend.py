"""Oracle 执行器：查询前开启只读事务、结束后回滚（只读备库访问 dblink 需要）。"""

from app.services.connections import ConnectionConfig
from app.services.gateway import OracleBackend


class FakeCursor:
    def __init__(self, conn: "FakeConn") -> None:
        self._conn = conn
        self.description = [("V",)]
        self.batches: list[list[tuple]] = []

    async def __aenter__(self) -> "FakeCursor":
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    async def execute(self, sql: str, params: tuple | None = None) -> None:
        self._conn.log.append(("execute", sql, params))

    async def fetchall(self) -> list[tuple]:
        return [(1,)]

    async def fetchmany(self, size: int) -> list[tuple]:
        return self.batches.pop(0) if self.batches else []


class FakeConn:
    def __init__(self) -> None:
        self.log: list[tuple] = []
        self.cur = FakeCursor(self)

    async def __aenter__(self) -> "FakeConn":
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    def cursor(self) -> FakeCursor:
        return self.cur

    async def rollback(self) -> None:
        self.log.append(("rollback",))


class FakePool:
    def __init__(self) -> None:
        self.conn = FakeConn()

    def acquire(self) -> FakeConn:
        return self.conn


def _backend() -> tuple[OracleBackend, FakeConn]:
    config = ConnectionConfig(
        id=None,
        name="oracle_test",
        type="oracle",
        host="oracle.example.com",
        port=1521,
        database="example_svc",
        username="sample_user",
        password="example_password",
    )
    backend = OracleBackend(config)
    pool = FakePool()
    backend._pool = pool
    return backend, pool.conn


async def test_execute_opens_read_only_transaction_then_rolls_back() -> None:
    backend, conn = _backend()
    columns, rows = await backend.execute("SELECT 1 AS v FROM DUAL", ())
    assert columns == ["V"]
    assert rows == [{"V": 1}]
    assert conn.log == [
        ("execute", "SET TRANSACTION READ ONLY", None),
        ("execute", "SELECT 1 AS v FROM DUAL", None),
        ("rollback",),
    ]


async def test_stream_rolls_back_after_draining() -> None:
    backend, conn = _backend()
    conn.cur.batches = [[(1,)], [(2,)], []]
    batches = []
    async for batch in backend.stream("SELECT 1 AS v FROM DUAL", ()):
        batches.append(batch)
    assert [len(rows) for _, rows in batches] == [1, 1]
    assert conn.log[0] == ("execute", "SET TRANSACTION READ ONLY", None)
    assert conn.log[-1] == ("rollback",)
    assert len(conn.log) == 3


async def test_stream_rolls_back_when_consumer_stops_early() -> None:
    backend, conn = _backend()
    conn.cur.batches = [[(1,)], [(2,)], [(3,)]]
    gen = backend.stream("SELECT 1 AS v FROM DUAL", ())
    first = await gen.__anext__()
    assert first[1] == [{"V": 1}]
    await gen.aclose()
    assert conn.log[-1] == ("rollback",)


async def test_execute_rolls_back_when_query_fails() -> None:
    backend, conn = _backend()

    class FailingCursor(FakeCursor):
        async def execute(self, sql: str, params: tuple | None = None) -> None:
            await super().execute(sql, params)
            if sql != "SET TRANSACTION READ ONLY":
                raise RuntimeError("boom")

    conn.cur = FailingCursor(conn)
    try:
        await backend.execute("SELECT 1 FROM DUAL", ())
    except RuntimeError:
        pass
    else:
        raise AssertionError("应向上抛出查询异常")
    assert conn.log[-1] == ("rollback",)
