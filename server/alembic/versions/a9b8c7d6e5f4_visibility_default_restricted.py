"""visibility default restricted

存量报表统一收紧为仅开发者和管理员可见；之后按需指定用户。
新建报表的默认值由模型改为 restricted。

Revision ID: a9b8c7d6e5f4
Revises: f3a4b5c6d7e8
Create Date: 2026-12-21 10:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "a9b8c7d6e5f4"
down_revision: str | Sequence[str] | None = "f3a4b5c6d7e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE dashboards SET visibility_scope = 'restricted' WHERE visibility_scope = 'all'"
    )


def downgrade() -> None:
    # 存量收紧是有意为之的数据变更，无法区分原本全员和后来收紧的报表，不自动回退
    pass
