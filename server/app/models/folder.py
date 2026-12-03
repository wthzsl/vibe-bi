"""报表目录：多级文件夹，带可见范围。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Folder(Base):
    __tablename__ = "folders"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("folders.id"), default=None)
    # 可见范围 JSON：{"scope": "all" | "departments" | "users", "targets": [...]}
    visibility_scope: Mapped[str] = mapped_column(String(512), default='{"scope": "all"}')
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
