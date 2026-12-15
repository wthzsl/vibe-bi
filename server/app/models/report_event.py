"""报表使用记录：谁在何时打开了哪张报表（分享页没有登录身份，用 source 区分）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ReportEvent(Base):
    __tablename__ = "report_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 分享页免登录，user_id 为空
    user_id: Mapped[int | None] = mapped_column(default=None, index=True)
    report_key: Mapped[str] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(16), default="open")
    # portal（平台内打开）| share（分享链接打开）
    source: Mapped[str] = mapped_column(String(16), default="portal")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
