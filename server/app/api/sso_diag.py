"""企微 SSO 只读诊断：返回账号同步所依赖的企微原始返回，便于定位部门/邮箱缺失。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import require_roles
from app.core.config import get_settings
from app.core.identity.registry import build_sso_providers
from app.core.identity.wecom import WeComError
from app.models import User

router = APIRouter(prefix="/api/admin/sso", tags=["admin"])

admin_only = require_roles("admin")


@router.get("/wecom/profile")
async def wecom_profile(
    userid: str = Query(
        ..., min_length=1, description="企微 userid，如审计日志 target 冒号后的部分"
    ),
    _: User = Depends(admin_only),
) -> dict:
    """只读：直连企微拉取指定成员的通讯录字段与部门列表，不做任何落库。"""
    provider = build_sso_providers(get_settings()).get("wecom")
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="企微登录方式未启用")

    try:
        profile = await provider._get_json("/cgi-bin/user/get", {"userid": userid}, with_token=True)
        departments = await provider._get_json("/cgi-bin/department/list", {}, with_token=True)
    except WeComError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    dept_id = str((profile.get("department") or [""])[0])
    matched = next(
        (item for item in departments.get("department") or [] if str(item.get("id")) == dept_id),
        None,
    )
    return {
        "userid": userid,
        "profile": profile,
        "department_match": matched,
        "department_total": len(departments.get("department") or []),
    }
