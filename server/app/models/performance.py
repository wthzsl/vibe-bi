"""性能管理配置：全局默认查询超时（单行表，管理员可在后台修改）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PerformanceSetting(Base):
    """全局性能配置：单行记录；未创建时回退到服务端配置的默认超时。"""

    __tablename__ = "performance_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    default_query_timeout_seconds: Mapped[int] = mapped_column(default=60)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
