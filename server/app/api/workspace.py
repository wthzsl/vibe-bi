"""云端工作区 API：看板文件由平台托管（清单 / 读 / 写 / 草稿预览）。

开发者（作者或 admin）在 Qoder 里通过 MCP 插件远程读写这些文件：
本地不存放报表文件，也不需要 dbt 或 Doris 权限，全部由平台管理。

文件白名单：asset.json / index.html / sample_data.json，其余一律拒绝（防路径穿越）。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_user_optional,
    get_user_role_codes,
    require_scope,
)
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    PREVIEW_TICKET_SECONDS,
    create_preview_ticket,
    decode_preview_ticket,
    decode_token,
)
from app.models import AuditLog, Dashboard, User
from app.schemas.token import PreviewTicket
from app.services import dashboard_service as svc
from app.services.tokens import SCOPE_WORKSPACE_READ, SCOPE_WORKSPACE_WRITE

router = APIRouter(prefix="/api/workspace", tags=["workspace"])

ALLOWED_FILES = ("asset.json", "index.html", "sample_data.json")
MAX_FILE_BYTES = 2 * 1024 * 1024  # HTML 另有 400KB 上限，其余文件最多 2MB


class FileWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=MAX_FILE_BYTES)


def workspace_dir(report_key: str) -> Path:
    return Path(get_settings().workspace_root) / report_key


async def _get_owned(db: AsyncSession, report_key: str, user: User) -> Dashboard:
    dashboard = await db.scalar(select(Dashboard).where(Dashboard.report_key == report_key))
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在")
    roles = await get_user_role_codes(db, user.id)
    try:
        svc.ensure_can_edit(dashboard, user, roles)
    except svc.DashboardPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    return dashboard


def _check_filename(name: str) -> None:
    if name not in ALLOWED_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不允许的文件: {name}（仅支持 {', '.join(ALLOWED_FILES)}）",
        )


def _file_size_limit(name: str) -> int:
    # HTML 资产与上传链路同限 400KB，避免超大页面拖垮预览与发布
    return 400_000 if name == "index.html" else MAX_FILE_BYTES


@router.get("")
async def list_workspace(
    user: User = Depends(require_scope(SCOPE_WORKSPACE_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """列出当前用户可开发的看板（作者或 admin）。"""
    roles = await get_user_role_codes(db, user.id)
    is_admin = "admin" in roles
    dashboards = (await db.scalars(select(Dashboard).order_by(Dashboard.id))).all()
    items: list[dict] = []
    for dashboard in dashboards:
        if not is_admin and dashboard.owner_id != user.id:
            continue
        root = workspace_dir(dashboard.report_key)
        files = (
            sorted(p.name for p in root.iterdir() if p.is_file() and p.name in ALLOWED_FILES)
            if root.exists()
            else []
        )
        items.append(
            {
                "report_key": dashboard.report_key,
                "name": dashboard.name,
                "status": dashboard.status,
                "files": files,
            }
        )
    return items


@router.get("/{report_key}/files")
async def list_files(
    report_key: str,
    user: User = Depends(require_scope(SCOPE_WORKSPACE_READ)),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    """列出某个看板的云端文件（名称 / 大小 / 修改时间）。"""
    await _get_owned(db, report_key, user)
    root = workspace_dir(report_key)
    if not root.exists():
        return []
    items: list[dict] = []
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.name not in ALLOWED_FILES:
            continue
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "updated_at": svc.iso(datetime.fromtimestamp(stat.st_mtime)),
            }
        )
    return items


@router.get("/{report_key}/files/{name}")
async def read_file(
    report_key: str,
    name: str,
    user: User = Depends(require_scope(SCOPE_WORKSPACE_READ)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """读取某个云端文件内容。"""
    await _get_owned(db, report_key, user)
    _check_filename(name)
    path = workspace_dir(report_key) / name
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"文件不存在: {name}")
    return {"name": name, "content": path.read_text(encoding="utf-8")}


@router.put("/{report_key}/files/{name}")
async def write_file(
    report_key: str,
    name: str,
    payload: FileWrite,
    user: User = Depends(require_scope(SCOPE_WORKSPACE_WRITE)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """写入云端文件（覆盖式），记审计日志。"""
    await _get_owned(db, report_key, user)
    _check_filename(name)
    if len(payload.content) > _file_size_limit(name):
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"文件过大: {name}（上限 {_file_size_limit(name)} 字符）",
        )

    root = workspace_dir(report_key)
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(payload.content, encoding="utf-8")

    db.add(
        AuditLog(
            user_id=user.id,
            action="workspace.write_file",
            target=report_key,
            detail=json.dumps({"file": name, "size": len(payload.content)}, ensure_ascii=False),
        )
    )
    await db.commit()
    return {"report_key": report_key, "name": name, "size": len(payload.content)}


def _build_preview_html(html: str, sample: dict) -> str:
    """把样例数据注入页面：window.vibeQuery 返回样例行（页面兜底逻辑兼容缺失）。"""
    queries = sample.get("queries") if isinstance(sample, dict) else {}
    inject = (
        "<script>\n"
        "window.__VIBE_SAMPLE__ = " + json.dumps(queries, ensure_ascii=False) + ";\n"
        "window.vibeQuery = function (queryId, params) {\n"
        "  var rows = (window.__VIBE_SAMPLE__ && window.__VIBE_SAMPLE__[queryId]) || [];\n"
        "  return Promise.resolve(rows);\n"
        "};\n"
        "</script>"
    )
    return html.replace("</head>", inject + "</head>", 1)


@router.post("/{report_key}/preview-ticket", response_model=PreviewTicket)
async def issue_preview_ticket(
    report_key: str,
    request: Request,
    user: User = Depends(require_scope(SCOPE_WORKSPACE_READ)),
    db: AsyncSession = Depends(get_db),
) -> PreviewTicket:
    """签发草稿预览票据：5 分钟短效、绑定报表，避免把登录态写进 URL。"""
    await _get_owned(db, report_key, user)
    ticket = create_preview_ticket(user.id, report_key)
    base = str(request.base_url).rstrip("/")
    return PreviewTicket(
        url=f"{base}/api/workspace/{report_key}/preview?ticket={ticket}",
        ticket=ticket,
        expires_in=PREVIEW_TICKET_SECONDS,
    )


@router.get("/{report_key}/preview", response_class=Response)
async def preview_draft(
    report_key: str,
    ticket: str | None = None,
    token: str | None = None,
    user: User | None = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """草稿预览：渲染云端 index.html 并注入样例数据（不连数据库）。

    取登录态三种方式，按优先级：`?ticket=`（推荐，短效且绑定报表）/ `?token=`
    （兼容旧用法，会把登录态放进 URL）/ 请求头 Bearer。
    """
    if user is None and ticket:
        decoded = decode_preview_ticket(ticket)
        if decoded is not None and decoded[1] == report_key:
            user = await db.get(User, decoded[0])
    if user is None and token:
        user_id = decode_token(token)
        if user_id is not None:
            user = await db.get(User, user_id)
    if user is None or user.status != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录")
    await _get_owned(db, report_key, user)
    root = workspace_dir(report_key)
    html_path = root / "index.html"
    if not html_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="草稿 index.html 不存在")

    html = html_path.read_text(encoding="utf-8")
    sample: dict = {}
    sample_path = root / "sample_data.json"
    if sample_path.exists():
        try:
            sample = json.loads(sample_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            sample = {}
    return Response(
        content=_build_preview_html(html, sample), media_type="text/html; charset=utf-8"
    )
