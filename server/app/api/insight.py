"""AI 点评接口：把报表汇总数据 + 字段口径交给大模型生成文字解读。

链路：登录校验 → 报表可见性 → manifest.insights → 走查询网关执行点评查询（同一套行级权限/审计）→
解析默认且启用的 AI 模型 → 汇总结果（默认最多 50 行）与口径说明拼提示词 → 调 OpenAI 兼容接口 →
按「报表 + 模型 + 口径 + 筛选条件 + 汇总结果」缓存 → 写审计。

只把汇总结果发给模型，不发明细；分享页（免登录）不提供点评。
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_user_role_codes
from app.api.query import QueryRequest, get_dashboard_store, run_query_core
from app.core.config import get_settings
from app.core.db import get_db
from app.models import AuditLog, Dashboard, User
from app.services import ai_models
from app.services import dashboard_service as dashboard_svc
from app.services.ai_models import AiModelError
from app.services.cache import TTLCache
from app.services.dashboard_store import DashboardNotFoundError, DashboardStore
from app.services.gateway import QueryExecutor, get_gateway

router = APIRouter(prefix="/api/insight", tags=["insight"])

_insight_cache = TTLCache(max_items=512)

SYSTEM_PROMPT = (
    "你是资深数据分析助手。用户会给出报表名称、当前筛选条件、字段说明（含口径与关注点）"
    "以及若干行汇总数据（JSON）。请用简体中文写一段点评，要求："
    "1. 第一句直接给核心结论，并引用关键数字；"
    "2. 指出值得注意的异常、变化或对比，只依据给定数据；"
    "3. 最后给一句可执行的建议；"
    "4. 不得编造未提供的数据或事实，数据不足以判断时直接说明；"
    "5. 不超过 250 字，用 2-4 条短句，不使用 Markdown 标题。"
)

EMPTY_DATA_TEXT = "当前筛选条件下没有可分析的数据，暂时无法生成点评。"


class InsightRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_id: str
    params: dict = {}


class InsightResponse(BaseModel):
    text: str
    model: str
    cache_hit: bool
    generated_at: str


def _truncate_rows(
    rows: list[dict], max_rows: int, max_chars: int = 6000
) -> tuple[list[dict], str]:
    """截断汇总结果：先按行数，再按序列化后的字符数，防止提示词过大。"""
    kept = list(rows[:max_rows])
    text = json.dumps(kept, ensure_ascii=False, default=str)
    while kept and len(text) > max_chars:
        kept = kept[:-1]
        text = json.dumps(kept, ensure_ascii=False, default=str)
    note = ""
    if len(kept) < len(rows):
        note = f"（查询共返回 {len(rows)} 行，仅提供前 {len(kept)} 行）"
    return kept, note


def _build_messages(
    name: str,
    description: str,
    params: dict,
    columns: list[str],
    rows_text: str,
    kept: int,
    note: str,
) -> list[dict]:
    user_text = "\n".join(
        [
            f"报表：{name}",
            f"当前筛选条件：{json.dumps(params, ensure_ascii=False, default=str)}",
            f"字段说明、口径与关注点：\n{description}",
            f"汇总数据（共 {kept} 行{note}，列为 {', '.join(columns)}）：\n{rows_text}",
        ]
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]


def _cache_key(
    report_id: str,
    model_id: int,
    model_name: str,
    description: str,
    params: dict,
    rows: list[dict],
) -> str:
    raw = "\x00".join(
        [
            report_id,
            str(model_id),
            model_name,
            description,
            json.dumps(params, sort_keys=True, ensure_ascii=False, default=str),
            json.dumps(rows, sort_keys=True, ensure_ascii=False, default=str),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@router.post("", response_model=InsightResponse)
async def generate_insight(
    payload: InsightRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    gateway: QueryExecutor = Depends(get_gateway),
    store: DashboardStore = Depends(get_dashboard_store),
) -> InsightResponse:
    """生成（或命中缓存返回）报表的 AI 点评；点评查询按当前查看者的行级权限执行。"""
    settings = get_settings()
    roles = await get_user_role_codes(db, user.id)

    try:
        config = await store.load(payload.report_id, viewer_id=user.id, viewer_roles=roles)
    except DashboardNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报表不存在") from None

    dashboard = await db.scalar(select(Dashboard).where(Dashboard.report_key == payload.report_id))
    if dashboard is not None and not await dashboard_svc.can_view(db, dashboard, user, roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该报表")

    insight = config.get("insights")
    if not isinstance(insight, dict) or not insight.get("query"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该报表未配置 AI 点评")

    model_row = await ai_models.get_active_model(db)
    if model_row is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="尚未配置可用的 AI 模型，请管理员在「AI 模型」页配置并设为默认",
        )
    try:
        model_config = ai_models.to_config(model_row)
    except AiModelError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    # 点评查询与普通取数共用同一链路：行级权限注入、LIMIT 收紧、审计记在查看者名下
    query_response = await run_query_core(
        QueryRequest(report_id=payload.report_id, query_id=insight["query"], params=payload.params),
        user,
        db,
        gateway,
        store,
        viewer_roles=roles,
        limit=settings.insight_max_rows,
    )

    rows = query_response.rows
    if not rows:
        return InsightResponse(
            text=EMPTY_DATA_TEXT,
            model=model_row.model,
            cache_hit=False,
            generated_at=datetime.now(UTC).isoformat(),
        )

    description = str(insight.get("description") or "")
    ttl = int(insight.get("cache_ttl", 300))
    key = _cache_key(
        payload.report_id, model_row.id, model_row.model, description, payload.params, rows
    )
    if ttl > 0:
        cached = _insight_cache.get(key)
        if cached is not None:
            return InsightResponse(
                text=cached["text"],
                model=model_row.model,
                cache_hit=True,
                generated_at=cached["generated_at"],
            )

    kept, note = _truncate_rows(rows, settings.insight_max_rows)
    rows_text = json.dumps(kept, ensure_ascii=False, default=str)
    messages = _build_messages(
        name=str(config.get("name") or payload.report_id),
        description=description,
        params=payload.params,
        columns=query_response.columns,
        rows_text=rows_text,
        kept=len(kept),
        note=note,
    )

    try:
        text = await ai_models.chat_completion(model_config, messages, max_tokens=512)
    except TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="AI 模型响应超时，请稍后重试"
        ) from None
    except AiModelError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"AI 点评生成失败：{exc}"
        ) from None

    generated_at = datetime.now(UTC).isoformat()
    if ttl > 0:
        _insight_cache.set(key, {"text": text, "generated_at": generated_at}, ttl)

    # 审计记录在查看者名下（与点评查询的 QueryLog 一致）；只记模型与行数，不记提示词内容
    db.add(
        AuditLog(
            user_id=user.id,
            action="ai_insight.generate",
            target=payload.report_id,
            detail=json.dumps(
                {"model": model_row.name, "rows": len(kept), "cached": False},
                ensure_ascii=False,
            ),
        )
    )
    await db.commit()

    return InsightResponse(
        text=text,
        model=model_row.model,
        cache_hit=False,
        generated_at=generated_at,
    )


@router.post("/clear-cache")
async def clear_cache(_: User = Depends(get_current_user)) -> dict:
    """管理辅助：清空 AI 点评文字缓存。"""
    _insight_cache.clear()
    return {"cleared": True}
