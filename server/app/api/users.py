"""用户目录接口：给报表可见范围选人做搜索，开发者与管理员可用。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.db import get_db
from app.models import User
from app.schemas.user import UserOption
from app.services import user_directory

router = APIRouter(prefix="/api/users", tags=["users"])

picker_only = require_roles("developer", "admin")


@router.get("/search", response_model=list[UserOption])
async def search_users(
    q: str = Query("", max_length=64),
    limit: int = Query(30, ge=1, le=100),
    developer_only: bool = Query(False, description="只搜开发者与管理员，用于转让负责人"),
    _: User = Depends(picker_only),
    db: AsyncSession = Depends(get_db),
) -> list[UserOption]:
    """按姓名、工号、部门搜索启用中的用户；用于可见范围指定用户与负责人转让。"""
    return await user_directory.search_user_options(db, q, limit, developer_only=developer_only)
