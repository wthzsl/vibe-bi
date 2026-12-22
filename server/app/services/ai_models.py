"""AI 模型服务：密钥加密、默认模型解析、OpenAI 兼容对话调用。

- 管理员在管理页维护模型（接口地址 / 模型名 / 密钥），AI 点评使用「默认且启用」的模型
- 密钥用 Fernet 加密落库，密钥派生与数据连接一致（CONNECTION_SECRET，留空回退 JWT_SECRET）
- 调用走 OpenAI 兼容的 <base_url>/chat/completions，本地 Ollama / vLLM 与云端服务通用
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import AiModel


class AiModelError(ValueError):
    """AI 模型配置或调用失败（对外转成可读提示）。"""


class AiModelConfigError(AiModelError):
    """密钥无法解密或地址配置非法。"""


@dataclass(frozen=True)
class AiModelConfig:
    name: str
    base_url: str
    model: str
    api_key: str


def normalize_base_url(value: str) -> str:
    """校验并规范化模型接口前缀：只接受 http/https；容忍误粘完整的 /chat/completions。"""
    url = value.strip().rstrip("/")
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")].rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("接口地址必须是 http:// 或 https:// 开头的完整地址")
    return url


def _fernet() -> Fernet:
    settings = get_settings()
    secret = settings.connection_secret or settings.jwt_secret
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_api_key(plain: str) -> str:
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_api_key(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise AiModelConfigError(
            "AI 模型密钥无法解密（加密密钥可能已变更），请在「AI 模型」页重新填写密钥"
        ) from exc


def to_config(row: AiModel) -> AiModelConfig:
    return AiModelConfig(
        name=row.name,
        base_url=row.base_url,
        model=row.model,
        api_key=decrypt_api_key(row.api_key_encrypted),
    )


async def get_default_model(db: AsyncSession) -> AiModel | None:
    return await db.scalar(select(AiModel).where(AiModel.is_default.is_(True)))


async def get_active_model(db: AsyncSession) -> AiModel | None:
    """AI 点评使用的模型：默认且启用；默认模型停用视为未配置（不悄悄换用其他模型）。"""
    row = await get_default_model(db)
    if row is None or not row.enabled:
        return None
    return row


_semaphore: asyncio.Semaphore | None = None


def _concurrency_limit() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(max(1, get_settings().insight_max_concurrency))
    return _semaphore


async def _post_chat(config: AiModelConfig, payload: dict, timeout: float) -> dict:
    """发一次对话请求，返回 choices[0].message；超时抛 TimeoutError，其余失败抛 AiModelError。"""
    url = f"{config.base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    try:
        # trust_env=False：本地模型直连，不吃系统代理环境变量
        async with (
            _concurrency_limit(),
            httpx.AsyncClient(timeout=timeout, trust_env=False) as client,
        ):
            response = await client.post(url, json=payload, headers=headers)
    except httpx.TimeoutException:
        raise TimeoutError("AI 模型响应超时") from None
    except httpx.HTTPError as exc:
        raise AiModelError(f"无法连接 AI 模型服务：{exc}") from exc

    if response.status_code >= 400:
        detail = response.text.strip()[:200]
        raise AiModelError(f"AI 模型返回错误（HTTP {response.status_code}）：{detail}")
    try:
        message = response.json()["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise AiModelError(
            "AI 模型返回格式不符合 OpenAI 兼容协议（缺少 choices[0].message）"
        ) from None
    if not isinstance(message, dict):
        raise AiModelError("AI 模型返回格式不符合 OpenAI 兼容协议（message 不是对象）")
    return message


def _message_text(message: dict) -> str:
    content = message.get("content")
    return content.strip() if isinstance(content, str) else ""


async def chat_completion(
    config: AiModelConfig,
    messages: list[dict],
    *,
    max_tokens: int = 512,
    timeout: float | None = None,
) -> str:
    """调用 OpenAI 兼容对话接口，返回助手回复文本；超时抛 TimeoutError，其余失败抛 AiModelError。"""
    settings = get_settings()
    limit_seconds = timeout if timeout is not None else settings.insight_timeout_seconds
    payload = {
        "model": config.model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "stream": False,
    }
    message = await _post_chat(config, payload, limit_seconds)
    text = _message_text(message)
    if not text and message.get("reasoning"):
        # Qwen3 等思考模型可能把 max_tokens 全花在 reasoning 上导致 content 为空（vLLM 场景）
        retry_payload = {**payload, "chat_template_kwargs": {"enable_thinking": False}}
        try:
            message = await _post_chat(config, retry_payload, limit_seconds)
            text = _message_text(message)
        except TimeoutError:
            raise
        except AiModelError:
            text = ""
    if not text:
        raise AiModelError("AI 模型返回了空内容")
    return text


async def probe_model(config: AiModelConfig, timeout: float = 15.0) -> str:
    """试连：发一条极短对话，同时验证接口可达与模型名可用，返回回复片段。"""
    reply = await chat_completion(
        config,
        [{"role": "user", "content": "ping"}],
        max_tokens=32,
        timeout=timeout,
    )
    return reply[:50]
