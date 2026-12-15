"""report events

Revision ID: c2e3f4a5b6d7
Revises: c1f2a3b4d5e6
Create Date: 2026-12-15 13:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c2e3f4a5b6d7"
down_revision: str | Sequence[str] | None = "c1f2a3b4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "report_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("report_key", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_report_events_report_key"), "report_events", ["report_key"], unique=False
    )
    op.create_index(op.f("ix_report_events_user_id"), "report_events", ["user_id"], unique=False)
    op.create_index(
        op.f("ix_report_events_created_at"), "report_events", ["created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_report_events_created_at"), table_name="report_events")
    op.drop_index(op.f("ix_report_events_user_id"), table_name="report_events")
    op.drop_index(op.f("ix_report_events_report_key"), table_name="report_events")
    op.drop_table("report_events")
