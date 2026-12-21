"""真实 Oracle 冒烟测试：默认跳过，设置 ENABLE_ORACLE_TESTS=1 后执行。

需要环境变量 ORACLE_HOST / ORACLE_PORT / ORACLE_SERVICE / ORACLE_USER / ORACLE_PASSWORD。
命令：ENABLE_ORACLE_TESTS=1 pytest -m oracle -q
"""

import os

import pytest

from app.services.connections import ConnectionConfig
from app.services.gateway import ConnectionGateway, ping_connection

pytestmark = [
    pytest.mark.oracle,
    pytest.mark.skipif(
        os.getenv("ENABLE_ORACLE_TESTS") != "1",
        reason="设置 ENABLE_ORACLE_TESTS=1 才执行真实 Oracle 测试",
    ),
]


def _config() -> ConnectionConfig:
    return ConnectionConfig(
        id=None,
        name="oracle_smoke",
        type="oracle",
        host=os.environ["ORACLE_HOST"],
        port=int(os.getenv("ORACLE_PORT", "1521")),
        database=os.environ["ORACLE_SERVICE"],
        username=os.environ["ORACLE_USER"],
        password=os.environ["ORACLE_PASSWORD"],
    )


async def test_ping_and_select_dual() -> None:
    config = _config()
    await ping_connection(config)
    gateway = ConnectionGateway()
    try:
        columns, rows = await gateway.execute("SELECT 1 AS v, SYSDATE AS ts FROM DUAL", (), config)
    finally:
        await gateway.close()
    assert columns == ["V", "TS"]
    assert rows[0]["V"] == 1
    assert isinstance(rows[0]["TS"], str)
