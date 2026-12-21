"""网关查询审计：谁、何时、查了什么、耗时多少。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class QueryLog(Base):
    __tablename__ = "query_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(index=True)
    report_id: Mapped[str] = mapped_column(String(128), index=True)
    query_id: Mapped[str] = mapped_column(String(128))
    # 执行该查询的数据连接名
    connection: Mapped[str] = mapped_column(String(32), default="doris", server_default="doris")
    # 编译后的 SQL（已注入行级过滤，参数化占位）
    sql_text: Mapped[str] = mapped_column(Text)
    row_count: Mapped[int] = mapped_column(default=0)
    duration_ms: Mapped[int] = mapped_column(default=0)
    cache_hit: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
