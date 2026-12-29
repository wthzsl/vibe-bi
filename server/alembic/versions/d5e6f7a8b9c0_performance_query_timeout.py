"""performance query timeout

性能管理：全局默认查询超时表 + 报表单独查询超时字段。

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-29 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5e6f7a8b9c0"
down_revision: str | Sequence[str] | None = "c4d5e6f7a8b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "performance_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "default_query_timeout_seconds",
            sa.Integer(),
            server_default="60",
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.add_column(
        "dashboards",
        sa.Column("query_timeout_seconds", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("dashboards", "query_timeout_seconds")
    op.drop_table("performance_settings")
