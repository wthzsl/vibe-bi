"""报表资产：声明式配置 + 版本快照 + 可见范围 + 分享链接。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Dashboard(Base):
    """报表主表：report_key 是对外唯一 id，前端与查询网关都用它。"""

    __tablename__ = "dashboards"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("folders.id"), default=None)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None, index=True)
    # active（已上线）| offline（已下线：对外隐身，保留上次上线的版本指针）| archived（已删除 = 软删除）
    # active + current_version_id 为空 = 未上线的隐式草稿态
    status: Mapped[str] = mapped_column(String(16), default="active")
    # 当前生效版本；不设外键以避开 dashboards ↔ dashboard_versions 的建表顺序循环
    # 指针为空表示从未发布；publish/rollback 才会移动指针
    current_version_id: Mapped[int | None] = mapped_column(default=None)
    # 可见范围：all（所有登录用户）| restricted（明细见 dashboard_visibility）
    visibility_scope: Mapped[str] = mapped_column(String(16), default="all")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class DashboardVersion(Base):
    """配置快照：每次保存/回滚都追加一条，发布只移动指针。"""

    __tablename__ = "dashboard_versions"
    __table_args__ = (UniqueConstraint("dashboard_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column()
    # 完整 manifest JSON（含 SQL，不含布局）
    config_json: Mapped[str] = mapped_column(Text)
    # 自包含 HTML 资产快照（随版本走；发布/回滚只移动 current_version_id 指针）
    asset_html: Mapped[str | None] = mapped_column(Text, default=None)
    note: Mapped[str | None] = mapped_column(String(255), default=None)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DashboardVisibility(Base):
    """可见范围明细：按用户 / 角色 / 部门授权。"""

    __tablename__ = "dashboard_visibility"
    __table_args__ = (UniqueConstraint("dashboard_id", "subject_type", "subject_value"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), index=True
    )
    # user | role | department
    subject_type: Mapped[str] = mapped_column(String(16))
    subject_value: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Share(Base):
    """分享链接：免登录只读，给帆软报表目录等外部系统挂外部链接；到期自动失效。"""

    __tablename__ = "shares"

    id: Mapped[int] = mapped_column(primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), index=True
    )
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # 当前仅 link（免登录只读）；取数按创建人的行级权限执行
    mode: Mapped[str] = mapped_column(String(16), default="link")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ShareVisit(Base):
    """分享链接访问记录：每次打开免登录链接记一条，用于集中审计（谁、何时、哪条链接）。"""

    __tablename__ = "share_visits"

    id: Mapped[int] = mapped_column(primary_key=True)
    share_id: Mapped[int] = mapped_column(ForeignKey("shares.id", ondelete="CASCADE"), index=True)
    visited_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    ip: Mapped[str | None] = mapped_column(String(64), default=None)
    user_agent: Mapped[str | None] = mapped_column(String(256), default=None)
