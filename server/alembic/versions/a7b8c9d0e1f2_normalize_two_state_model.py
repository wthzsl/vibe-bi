"""normalize dashboards into the two-state model

平台只剩「已上线 / 已下线」两种状态，且保存版本即指向该版本并回到下线。
历史数据里 active + 指针为空表示旧版隐式草稿，需要归一：
  1. 有历史快照的，把指针指向最新快照；
  2. 仍没有指针的，状态改为 offline。
已上线（active + 指针非空）与已下线（offline）保持不变。

Revision ID: a7b8c9d0e1f2
Revises: d8e9f0a1b2c3
Create Date: 2026-12-10 10:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: str | Sequence[str] | None = 'd8e9f0a1b2c3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade data."""
    op.execute(
        "UPDATE dashboards SET current_version_id = ("
        " SELECT v.id FROM dashboard_versions v"
        " WHERE v.dashboard_id = dashboards.id"
        " ORDER BY v.version DESC LIMIT 1"
        ") WHERE status = 'active' AND current_version_id IS NULL"
        " AND EXISTS (SELECT 1 FROM dashboard_versions v2"
        " WHERE v2.dashboard_id = dashboards.id)"
    )
    op.execute(
        "UPDATE dashboards SET status = 'offline'"
        " WHERE status = 'active' AND current_version_id IS NULL"
    )


def downgrade() -> None:
    """Downgrade data.

    指针归一不可逆（无法区分此前是否指向历史快照）；只把没有指针的 offline 行还原为 active。
    """
    op.execute(
        "UPDATE dashboards SET status = 'active'"
        " WHERE status = 'offline' AND current_version_id IS NULL"
    )
