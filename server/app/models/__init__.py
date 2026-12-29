"""ORM 模型统一导出：Alembic autogenerate 与 create_all 依赖此处导入全部模型。"""

from app.models.ai_model import AiModel
from app.models.audit import AuditLog
from app.models.base import Base
from app.models.connection import DataConnection
from app.models.dashboard import (
    Dashboard,
    DashboardVersion,
    DashboardVisibility,
    Share,
)
from app.models.data_asset import DataAsset
from app.models.department import Department
from app.models.favorite import Favorite
from app.models.folder import Folder
from app.models.performance import PerformanceSetting
from app.models.query_log import QueryLog
from app.models.report_event import ReportEvent
from app.models.token import UserToken
from app.models.user import (
    GroupAttribute,
    Role,
    User,
    UserAttribute,
    UserGroup,
    UserGroupMember,
    UserRole,
)

__all__ = [
    "Base",
    "User",
    "Role",
    "UserRole",
    "UserAttribute",
    "UserGroup",
    "UserGroupMember",
    "GroupAttribute",
    "Department",
    "DataAsset",
    "DataConnection",
    "AiModel",
    "Favorite",
    "Folder",
    "PerformanceSetting",
    "AuditLog",
    "QueryLog",
    "ReportEvent",
    "UserToken",
    "Dashboard",
    "DashboardVersion",
    "DashboardVisibility",
    "Share",
]
