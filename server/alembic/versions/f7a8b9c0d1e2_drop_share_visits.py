"""drop unused share_visits table

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-31 17:20:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, Sequence[str], None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEX_NAME = "ix_share_visits_share_id"


def upgrade() -> None:
    """Upgrade schema.

    share_visits（记录分享页访问的 IP 与 UA）在建表后从未被任何代码读写，
    分享访问统计已收敛到 report_events 与 dashboards.view_count。
    """
    op.drop_index(INDEX_NAME, table_name="share_visits")
    op.drop_table("share_visits")


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table(
        "share_visits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("share_id", sa.Integer(), nullable=False),
        sa.Column(
            "visited_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(["share_id"], ["shares.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(INDEX_NAME, "share_visits", ["share_id"], unique=False)
