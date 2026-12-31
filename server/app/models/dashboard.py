"""报表资产：声明式配置 + 版本快照 + 可见范围 + 分享链接。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# 报表正文可达数十万字符，MySQL 的 TEXT 上限只有 64KB；SQLite 的 TEXT 本就无长度限制
LONG_TEXT = Text().with_variant(LONGTEXT(), "mysql")


class Dashboard(Base):
    """报表主表：report_key 是对外唯一 id，前端与查询网关都用它。"""

    __tablename__ = "dashboards"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("folders.id"), default=None)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None, index=True)
    # active（已上线，业务用户可见）| offline（已下线：对外隐身，保留当前版本供作者预览）
    # | archived（已删除 = 软删除）；保存不改状态：已上线报表保存后立即用新版本，新报表默认下线
    status: Mapped[str] = mapped_column(String(16), default="offline")
    # 当前生效版本；不设外键以避开 dashboards ↔ dashboard_versions 的建表顺序循环
    # 保存/回滚都会把指针指向新版本；指针为空表示还没有保存过版本
    current_version_id: Mapped[int | None] = mapped_column(default=None)
    # 可见范围：all（所有登录用户）| restricted（默认仅开发者和管理员，可追加指定用户）
    visibility_scope: Mapped[str] = mapped_column(String(16), default="restricted")
    # 性能管理：该报表单独设置的查询超时（秒）；为空表示跟随全局默认超时
    query_timeout_seconds: Mapped[int | None] = mapped_column(default=None)
    # 累计访问次数：打开报表或分享页各 +1，只留总数、不记明细
    view_count: Mapped[int] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class DashboardVersion(Base):
    """配置快照：每次保存/回滚都追加一条并指向它，上线只改状态不动版本。"""

    __tablename__ = "dashboard_versions"
    __table_args__ = (UniqueConstraint("dashboard_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column()
    # 完整 manifest JSON（含 SQL，不含布局）
    config_json: Mapped[str] = mapped_column(LONG_TEXT)
    # 自包含 HTML 资产快照（随版本走；保存/回滚会把指针指向新版本）
    asset_html: Mapped[str | None] = mapped_column(LONG_TEXT, default=None)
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
    # 当前仅 link（免登录只读）；生成人为开发者/管理员，权限即全部数据
    mode: Mapped[str] = mapped_column(String(16), default="link")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
