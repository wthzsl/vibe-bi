"""longtext report payloads

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-31 16:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, Sequence[str], None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (列名, 是否可空)
_COLUMNS = (("config_json", False), ("asset_html", True))


def _is_mysql() -> bool:
    """MySQL 的 TEXT 上限 64KB，报表正文（HTML 允许 40 万字符）必须换成 LONGTEXT。
    SQLite 的 TEXT 本就无长度限制，无需变更，也无法用 ALTER COLUMN 改类型。
    """
    return op.get_bind().dialect.name == "mysql"


def upgrade() -> None:
    """Upgrade schema."""
    if not _is_mysql():
        return
    for name, nullable in _COLUMNS:
        op.alter_column(
            "dashboard_versions",
            name,
            existing_type=sa.Text(),
            type_=mysql.LONGTEXT(),
            existing_nullable=nullable,
            nullable=nullable,
        )


def downgrade() -> None:
    """Downgrade schema."""
    if not _is_mysql():
        return
    for name, nullable in _COLUMNS:
        op.alter_column(
            "dashboard_versions",
            name,
            existing_type=mysql.LONGTEXT(),
            type_=sa.Text(),
            existing_nullable=nullable,
            nullable=nullable,
        )
