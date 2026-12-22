"""AI 模型管理 API（仅 admin）：增删改、启停、设默认、测试连通。

密钥只写不读：接口只返回 has_api_key 标记，密文用 Fernet 加密落库；
模型调用走 OpenAI 兼容接口（本地 Ollama / vLLM 与云端服务通用），AI 点评使用默认模型。
"""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.db import get_db
from app.models import AiModel, AuditLog, User
from app.services import ai_models
from app.services.ai_models import (
    AiModelConfig,
    AiModelConfigError,
    AiModelError,
    decrypt_api_key,
    encrypt_api_key,
    normalize_base_url,
)

router = APIRouter(prefix="/api/admin/ai-models", tags=["ai-models"])

admin_only = require_roles("admin")


class AIModelCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    base_url: str = Field(min_length=8, max_length=255)
    model: str = Field(min_length=1, max_length=128)
    api_key: str = Field(default="", max_length=512)
    is_default: bool = False
    enabled: bool = True

    @field_validator("name", "model")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("不能为空")
        return stripped

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        return normalize_base_url(value)


class AIModelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    base_url: str | None = Field(default=None, min_length=8, max_length=255)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    # 留空表示不改密钥
    api_key: str | None = Field(default=None, max_length=512)
    is_default: bool | None = None
    enabled: bool | None = None

    @field_validator("name", "model")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("不能为空")
        return stripped

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str | None) -> str | None:
        return normalize_base_url(value) if value is not None else None


class AIModelProbe(BaseModel):
    """编辑表单里未保存的配置试连；api_key 留空且带 model_id 时用已保存密钥。"""

    model_config = ConfigDict(extra="forbid")

    model_id: int | None = None
    base_url: str = Field(min_length=8, max_length=255)
    model: str = Field(min_length=1, max_length=128)
    api_key: str = Field(default="", max_length=512)

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        return normalize_base_url(value)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _item(row: AiModel) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "base_url": row.base_url,
        "model": row.model,
        "is_default": row.is_default,
        "enabled": row.enabled,
        "has_api_key": bool(row.api_key_encrypted),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


async def _get_or_404(db: AsyncSession, model_id: int) -> AiModel:
    row = await db.get(AiModel, model_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI 模型不存在")
    return row


async def _ensure_name_free(db: AsyncSession, name: str, keep_id: int | None = None) -> None:
    stmt = select(AiModel.id).where(AiModel.name == name)
    if keep_id is not None:
        stmt = stmt.where(AiModel.id != keep_id)
    if await db.scalar(stmt) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"模型名称已存在：{name}")


async def _clear_default(db: AsyncSession, keep_id: int | None = None) -> None:
    stmt = update(AiModel).where(AiModel.is_default.is_(True))
    if keep_id is not None:
        stmt = stmt.where(AiModel.id != keep_id)
    await db.execute(stmt.values(is_default=False))


async def _probe(config: AiModelConfig) -> dict:
    try:
        reply = await ai_models.probe_model(config)
    except TimeoutError as exc:
        return {"ok": False, "message": str(exc) or "连接超时（15 秒）"}
    except AiModelError as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - 网络/解析异常类型多，原样转成界面提示
        return {"ok": False, "message": f"试连失败：{exc}"}
    return {"ok": True, "message": f"连接成功，模型回复：{reply}"}


@router.get("")
async def list_models(db: AsyncSession = Depends(get_db), _: User = Depends(admin_only)) -> dict:
    """AI 模型清单（默认模型优先、名称排序），不返回密钥。"""
    rows = (
        await db.scalars(select(AiModel).order_by(AiModel.is_default.desc(), AiModel.name))
    ).all()
    return {"items": [_item(row) for row in rows], "total": len(rows)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_model(
    payload: AIModelCreate,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """新建 AI 模型：名称唯一，设为默认时自动取消其他模型的默认标记。"""
    await _ensure_name_free(db, payload.name)
    if payload.is_default:
        await _clear_default(db)
    row = AiModel(
        name=payload.name,
        base_url=payload.base_url,
        model=payload.model,
        api_key_encrypted=encrypt_api_key(payload.api_key),
        is_default=payload.is_default,
        enabled=payload.enabled,
    )
    db.add(row)
    await db.flush()
    db.add(
        AuditLog(
            user_id=operator.id,
            action="ai_model.create",
            target=row.name,
            detail=json.dumps(
                {"base_url": row.base_url, "model": row.model, "is_default": row.is_default},
                ensure_ascii=False,
            ),
        )
    )
    await db.commit()
    await db.refresh(row)
    return _item(row)


@router.put("/{model_id}")
async def update_model(
    model_id: int,
    payload: AIModelUpdate,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> dict:
    """修改 AI 模型：api_key 留空/不传则保留原密钥。"""
    row = await _get_or_404(db, model_id)
    changed: list[str] = []
    if payload.name is not None and payload.name != row.name:
        await _ensure_name_free(db, payload.name, keep_id=row.id)
        row.name = payload.name
        changed.append("name")
    if payload.base_url is not None and payload.base_url != row.base_url:
        row.base_url = payload.base_url
        changed.append("base_url")
    if payload.model is not None and payload.model != row.model:
        row.model = payload.model
        changed.append("model")
    if payload.api_key:
        row.api_key_encrypted = encrypt_api_key(payload.api_key)
        changed.append("api_key")
    if payload.enabled is not None and payload.enabled != row.enabled:
        row.enabled = payload.enabled
        changed.append("enabled")
    if payload.is_default is not None and payload.is_default != row.is_default:
        if payload.is_default:
            await _clear_default(db, keep_id=row.id)
        row.is_default = payload.is_default
        changed.append("is_default")

    db.add(
        AuditLog(
            user_id=operator.id,
            action="ai_model.update",
            target=row.name,
            detail=json.dumps({"changed": changed}, ensure_ascii=False),
        )
    )
    await db.commit()
    await db.refresh(row)
    return _item(row)


@router.delete("/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model(
    model_id: int,
    db: AsyncSession = Depends(get_db),
    operator: User = Depends(admin_only),
) -> None:
    """删除 AI 模型：默认模型不能删（先设其他模型为默认），删除后点评按未配置处理。"""
    row = await _get_or_404(db, model_id)
    if row.is_default:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="默认 AI 模型不能删除，请先把其他模型设为默认",
        )
    name = row.name
    detail = {"base_url": row.base_url, "model": row.model}
    await db.delete(row)
    db.add(
        AuditLog(
            user_id=operator.id,
            action="ai_model.delete",
            target=name,
            detail=json.dumps(detail, ensure_ascii=False),
        )
    )
    await db.commit()


@router.post("/probe")
async def probe_model(
    payload: AIModelProbe,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> dict:
    """按表单当前值试连（不必先保存）；api_key 留空时编辑场景复用已保存密钥。"""
    api_key = payload.api_key
    if not api_key and payload.model_id is not None:
        saved = await _get_or_404(db, payload.model_id)
        try:
            api_key = decrypt_api_key(saved.api_key_encrypted)
        except AiModelConfigError as exc:
            return {"ok": False, "message": str(exc)}
    config = AiModelConfig(
        name="probe", base_url=payload.base_url, model=payload.model, api_key=api_key
    )
    return await _probe(config)


@router.post("/{model_id}/test")
async def test_model(
    model_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(admin_only),
) -> dict:
    """按已保存配置试连并做一次极短对话，返回 ok/message（不抛 500）。"""
    row = await _get_or_404(db, model_id)
    try:
        config = ai_models.to_config(row)
    except AiModelConfigError as exc:
        return {"ok": False, "message": str(exc)}
    return await _probe(config)
