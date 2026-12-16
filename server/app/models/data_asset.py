"""数据资产：平台登记的表级资产与业务域标签（权限判定的依据）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DataAsset(Base):
    """一张表一条资产；tags 为 JSON 数组，第 0 个元素是业务域 code，其余标签暂不参与权限。"""

    __tablename__ = "data_assets"
    __table_args__ = (UniqueConstraint("datasource", "database_name", "table_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    datasource: Mapped[str] = mapped_column(String(32), default="doris", server_default="doris")
    database_name: Mapped[str] = mapped_column(String(128))
    table_name: Mapped[str] = mapped_column(String(128))
    comment: Mapped[str] = mapped_column(String(1024), default="", server_default="")
    tags: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    # Doris 里已不存在的表只标失效、不物理删除，标签保留
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
