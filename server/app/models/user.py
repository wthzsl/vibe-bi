"""用户、角色、属性、用户组：权限体系的数据基础。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 身份锚点：本地登录为 "mock:<工号>"，SSO 自动建号为 "<provider>:<外部ID>"
    external_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    # 账号来源：local / wecom / 后续其它 IdP
    auth_provider: Mapped[str] = mapped_column(String(16), default="local", server_default="local")
    name: Mapped[str] = mapped_column(String(64))
    department: Mapped[str | None] = mapped_column(String(128), default=None)
    # PBKDF2 编码串；空值表示该账号尚未设置密码（无法登录）
    password_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[int] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )


class UserAttribute(Base):
    """用户属性：行级权限注入的来源，如 dept_id / region。"""

    __tablename__ = "user_attributes"
    __table_args__ = (UniqueConstraint("user_id", "attr_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    attr_key: Mapped[str] = mapped_column(String(64))
    attr_value: Mapped[str] = mapped_column(String(255))


class UserGroup(Base):
    __tablename__ = "user_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))


class UserGroupMember(Base):
    __tablename__ = "user_group_members"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    group_id: Mapped[int] = mapped_column(
        ForeignKey("user_groups.id", ondelete="CASCADE"), primary_key=True
    )


class GroupAttribute(Base):
    __tablename__ = "group_attributes"
    __table_args__ = (UniqueConstraint("group_id", "attr_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("user_groups.id", ondelete="CASCADE"), index=True
    )
    attr_key: Mapped[str] = mapped_column(String(64))
    attr_value: Mapped[str] = mapped_column(String(255))
