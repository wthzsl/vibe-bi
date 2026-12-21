"""数据连接：平台可访问的数据库连接注册表（Doris / Oracle 等），报表 SQL 通过连接名绑定。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DataConnection(Base):
    __tablename__ = "data_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 连接名：报表 manifest 的 query.connection 引用的就是它，创建后不可改名
    name: Mapped[str] = mapped_column(String(32), unique=True)
    # doris | oracle
    type: Mapped[str] = mapped_column(String(16))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    # Doris 为默认库名；Oracle 为服务名（service_name）
    database: Mapped[str] = mapped_column(String(128), default="", server_default="")
    username: Mapped[str] = mapped_column(String(128))
    password_encrypted: Mapped[str] = mapped_column(Text)
    # 默认连接：报表 SQL 未写 connection 时使用，全平台仅一条
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
