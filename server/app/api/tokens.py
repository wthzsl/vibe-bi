"""个人访问令牌 API：门户里生成 / 查看 / 撤销，供 MCP 远程开发使用。

安全约束：
- 明文只出现在创建响应里一次，之后只能看到前缀；
- 令牌管理只允许门户登录态操作，防止用令牌再签发令牌（提权）；
- 每次生成 / 撤销都写审计。
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Credential, get_credential
from app.core.db import get_db
from app.models import AuditLog, User, UserToken
from app.schemas.token import TokenCreate, TokenCreated, TokenItem
from app.services import tokens as svc

router = APIRouter(prefix="/api/tokens", tags=["tokens"])


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(microsecond=0).isoformat() + "Z"


def _status(record: UserToken) -> str:
    if record.revoked_at is not None:
        return "revoked"
    if record.expires_at is not None:
        now = datetime.now(UTC).replace(tzinfo=None)
        if record.expires_at <= now:
            return "expired"
    return "active"


def _to_item(record: UserToken) -> TokenItem:
    return TokenItem(
        id=record.id,
        name=record.name,
        display_prefix=record.display_prefix,
        scopes=sorted(svc.parse_scopes(record.scopes)),
        status=_status(record),
        expires_at=_iso(record.expires_at),
        last_used_at=_iso(record.last_used_at),
        created_at=_iso(record.created_at),
    )


async def require_session_user(credential: Credential = Depends(get_credential)) -> User:
    """令牌管理需要门户登录态（个人令牌不能管理令牌）。"""
    if credential.scopes is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="请登录门户后管理访问令牌",
        )
    return credential.user


@router.get("", response_model=list[TokenItem])
async def list_tokens(
    user: User = Depends(require_session_user),
    db: AsyncSession = Depends(get_db),
) -> list[TokenItem]:
    """列出自己的令牌（不含明文）。"""
    return [_to_item(record) for record in await svc.list_for_user(db, user.id)]


@router.post("", response_model=TokenCreated, status_code=status.HTTP_201_CREATED)
async def create_token(
    payload: TokenCreate,
    request: Request,
    user: User = Depends(require_session_user),
    db: AsyncSession = Depends(get_db),
) -> TokenCreated:
    """新建令牌，返回明文 + 可直接粘贴的 MCP 环境变量。"""
    try:
        record, plain = await svc.issue_token(
            db,
            user_id=user.id,
            name=payload.name.strip(),
            scopes=payload.scopes,
            expires_days=payload.expires_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    db.add(
        AuditLog(
            user_id=user.id,
            action="token.create",
            target=str(record.id),
            detail=f"name={record.name};scopes={record.scopes}",
        )
    )
    await db.commit()

    item = _to_item(record)
    return TokenCreated(
        **item.model_dump(),
        token=plain,
        mcp_env={
            "VIBE_API_URL": str(request.base_url).rstrip("/"),
            "VIBE_TOKEN": plain,
        },
    )


@router.delete("/{token_id}")
async def revoke_token(
    token_id: int,
    user: User = Depends(require_session_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """撤销令牌（立即失效，幂等）。"""
    record = await svc.revoke(db, token_id, user.id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="令牌不存在")
    db.add(AuditLog(user_id=user.id, action="token.revoke", target=str(token_id)))
    await db.commit()
    return {"id": token_id, "status": "revoked"}
