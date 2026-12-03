"""merge draft status into active

去掉 dashboards.status 的 'draft' 与 'production' 两态，合并为单一 'active'。
"是否已发布" 改由 current_version_id 是否为空来隐式表达：
  - active + 指针为空 = 未发布（隐式草稿态，对外隐身）
  - active + 指针非空 = 已发布
  - archived          = 软删除

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-11-02 15:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. 老 draft 行可能因为旧版 create_dashboard 移动过指针，先清空以保留"未发布"语义
    op.execute(
        "UPDATE dashboards SET current_version_id = NULL WHERE status = 'draft'"
    )
    # 2. draft / production 合并为 active
    op.execute(
        "UPDATE dashboards SET status = 'active' WHERE status IN ('draft', 'production')"
    )


def downgrade() -> None:
    """Downgrade schema.

    按指针是否为空把 active 拆回 draft / production；archived 不动。
    注意：老 draft + 指针非空的历史状态无法精确恢复（upgrade 已清空指针），
    downgrade 后会变成 draft + 指针空，语义上仍是"未发布"，可接受。
    """
    op.execute(
        "UPDATE dashboards SET status = 'draft' "
        "WHERE status = 'active' AND current_version_id IS NULL"
    )
    op.execute(
        "UPDATE dashboards SET status = 'production' "
        "WHERE status = 'active' AND current_version_id IS NOT NULL"
    )
