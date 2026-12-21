"""真实 Doris 冒烟测试：默认跳过，设置 ENABLE_DORIS_TESTS=1 后执行。

命令：ENABLE_DORIS_TESTS=1 pytest -m doris -q
说明：网关只读账号 readonly，任何写入都会在数据库层被拒。
"""

import os

import pytest

from app.services.connections import legacy_doris_config
from app.services.gateway import ConnectionGateway

pytestmark = [
    pytest.mark.doris,
    pytest.mark.skipif(
        os.getenv("ENABLE_DORIS_TESTS") != "1",
        reason="设置 ENABLE_DORIS_TESTS=1 才执行真实 Doris 测试",
    ),
]


async def test_select_one() -> None:
    gateway = ConnectionGateway()
    try:
        columns, rows = await gateway.execute("SELECT 1 AS v", (), legacy_doris_config())
    finally:
        await gateway.close()
    assert columns == ["v"]
    assert rows[0]["v"] == 1


async def test_query_ads_table() -> None:
    gateway = ConnectionGateway()
    try:
        columns, rows = await gateway.execute(
            "SELECT * FROM ads.example_sales LIMIT 5", (), legacy_doris_config()
        )
    finally:
        await gateway.close()
    assert len(columns) > 0
    assert len(rows) <= 5
