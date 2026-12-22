"""AI 模型管理：管理 API（密钥只写不读/默认切换/试连）、加密与默认模型解析。"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token
from app.models import AiModel, AuditLog
from app.services import ai_models as ai_models_service
from app.services.ai_models import (
    AiModelConfig,
    AiModelConfigError,
    decrypt_api_key,
    encrypt_api_key,
    normalize_base_url,
)


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _admin_headers(make_user, name: str = "admin_ai") -> dict:
    admin = await make_user(name, "admin")
    return _h(create_access_token(admin.id))


def _payload(**overrides) -> dict:
    payload = {
        "name": "local_qwen",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "api_key": "",
        "is_default": False,
        "enabled": True,
    }
    payload.update(overrides)
    return payload


# ---------- 纯逻辑：地址规范化 / 密钥加解密 / 默认模型解析 ----------


def test_normalize_base_url() -> None:
    assert normalize_base_url(" http://127.0.0.1:11434/v1/ ") == "http://127.0.0.1:11434/v1"
    assert normalize_base_url("https://llm.example.com/v1") == "https://llm.example.com/v1"
    # 容忍误粘完整的 /chat/completions 端点地址
    assert (
        normalize_base_url("http://127.0.0.1:8000/vllm/v1/chat/completions/")
        == "http://127.0.0.1:8000/vllm/v1"
    )
    for bad in ("ftp://127.0.0.1/v1", "127.0.0.1:11434/v1", "http://", ""):
        with pytest.raises(ValueError):
            normalize_base_url(bad)


async def test_chat_completion_retries_without_thinking_for_reasoning_model(monkeypatch) -> None:
    config = AiModelConfig(
        name="local_qwen", base_url="http://127.0.0.1:8000/v1", model="qwen3", api_key=""
    )
    calls: list[dict] = []

    async def fake_post(cfg: AiModelConfig, payload: dict, timeout: float) -> dict:
        calls.append(payload)
        if len(calls) == 1:
            return {"role": "assistant", "content": None, "reasoning": "thinking..."}
        return {"role": "assistant", "content": "  好的  "}

    monkeypatch.setattr(ai_models_service, "_post_chat", fake_post)
    text = await ai_models_service.chat_completion(
        config, [{"role": "user", "content": "ping"}], max_tokens=8
    )
    assert text == "好的"
    assert len(calls) == 2
    assert "chat_template_kwargs" not in calls[0]
    assert calls[1]["chat_template_kwargs"] == {"enable_thinking": False}


async def test_chat_completion_empty_content_without_reasoning(monkeypatch) -> None:
    config = AiModelConfig(
        name="local_qwen", base_url="http://127.0.0.1:8000/v1", model="qwen3", api_key=""
    )
    calls: list[dict] = []

    async def fake_post(cfg: AiModelConfig, payload: dict, timeout: float) -> dict:
        calls.append(payload)
        return {"role": "assistant", "content": ""}

    monkeypatch.setattr(ai_models_service, "_post_chat", fake_post)
    with pytest.raises(ai_models_service.AiModelError, match="空内容"):
        await ai_models_service.chat_completion(config, [{"role": "user", "content": "ping"}])
    assert len(calls) == 1


def test_api_key_roundtrip_and_tamper() -> None:
    token = encrypt_api_key("sample-key")
    assert token != "sample-key"
    assert decrypt_api_key(token) == "sample-key"
    assert encrypt_api_key("") == ""
    assert decrypt_api_key("") == ""
    with pytest.raises(AiModelConfigError):
        decrypt_api_key("not-a-valid-token")


async def test_get_active_model_requires_enabled_default(db_session) -> None:
    assert await ai_models_service.get_active_model(db_session) is None

    row = AiModel(
        name="local_qwen",
        base_url="http://127.0.0.1:11434/v1",
        model="qwen2.5:7b",
        api_key_encrypted="",
        is_default=True,
        enabled=False,
    )
    db_session.add(row)
    await db_session.commit()
    assert await ai_models_service.get_active_model(db_session) is None

    row.enabled = True
    await db_session.commit()
    active = await ai_models_service.get_active_model(db_session)
    assert active is not None and active.name == "local_qwen"


# ---------- 管理 API：CRUD / 密钥只写不读 / 默认切换 / 试连 ----------


async def test_admin_ai_model_crud_and_secret_masking(
    client: AsyncClient, make_user, db_session, monkeypatch
) -> None:
    admin_h = await _admin_headers(make_user)
    dev = await make_user("dev_ai", "developer")
    dev_h = _h(create_access_token(dev.id))

    assert (await client.get("/api/admin/ai-models", headers=dev_h)).status_code == 403

    # 地址非法由模型校验拦截
    bad = await client.post(
        "/api/admin/ai-models", json=_payload(base_url="ftp://127.0.0.1/v1"), headers=admin_h
    )
    assert bad.status_code == 422

    created = await client.post(
        "/api/admin/ai-models",
        json=_payload(api_key="sample-key", is_default=True),
        headers=admin_h,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "local_qwen"
    assert body["is_default"] is True
    assert body["has_api_key"] is True
    assert "api_key" not in body
    assert "api_key_encrypted" not in body

    row = await db_session.scalar(select(AiModel).where(AiModel.name == "local_qwen"))
    assert row is not None
    assert row.api_key_encrypted != "sample-key"
    assert decrypt_api_key(row.api_key_encrypted) == "sample-key"

    # 重名拒绝
    dup = await client.post("/api/admin/ai-models", json=_payload(), headers=admin_h)
    assert dup.status_code == 409

    # 第二个模型设为默认：旧的默认标记自动清掉
    second = await client.post(
        "/api/admin/ai-models",
        json=_payload(name="vllm_main", base_url="http://127.0.0.1:8000/v1", is_default=True),
        headers=admin_h,
    )
    assert second.status_code == 201, second.text
    listed = (await client.get("/api/admin/ai-models", headers=admin_h)).json()
    defaults = [item["name"] for item in listed["items"] if item["is_default"]]
    assert defaults == ["vllm_main"]
    assert listed["items"][0]["name"] == "vllm_main"
    assert listed["total"] == 2

    # 更新：api_key 留空不改密文，填写才换
    old_encrypted = row.api_key_encrypted
    updated = await client.put(
        f"/api/admin/ai-models/{body['id']}",
        json={"model": "qwen2.5:14b", "api_key": ""},
        headers=admin_h,
    )
    assert updated.status_code == 200
    assert updated.json()["model"] == "qwen2.5:14b"
    await db_session.refresh(row)
    assert row.api_key_encrypted == old_encrypted

    changed = await client.put(
        f"/api/admin/ai-models/{body['id']}",
        json={"api_key": "new-key", "enabled": False},
        headers=admin_h,
    )
    assert changed.status_code == 200
    assert changed.json()["has_api_key"] is True
    assert changed.json()["enabled"] is False
    await db_session.refresh(row)
    assert decrypt_api_key(row.api_key_encrypted) == "new-key"

    # 默认模型不能删；非默认可删
    default_row = await db_session.scalar(select(AiModel).where(AiModel.name == "vllm_main"))
    assert (
        await client.delete(f"/api/admin/ai-models/{default_row.id}", headers=admin_h)
    ).status_code == 400
    assert (
        await client.delete(f"/api/admin/ai-models/{body['id']}", headers=admin_h)
    ).status_code == 204

    actions = (
        await db_session.scalars(select(AuditLog.action).where(AuditLog.action.like("ai_model.%")))
    ).all()
    assert sorted(actions) == [
        "ai_model.create",
        "ai_model.create",
        "ai_model.delete",
        "ai_model.update",
        "ai_model.update",
    ]


async def test_ai_model_test_connection_and_probe(
    client: AsyncClient, make_user, monkeypatch
) -> None:
    admin_h = await _admin_headers(make_user, "admin_ai2")
    created = (
        await client.post(
            "/api/admin/ai-models",
            json=_payload(api_key="saved-key", is_default=True),
            headers=admin_h,
        )
    ).json()

    seen: list[AiModelConfig] = []

    async def ok_probe(config: AiModelConfig, timeout: float = 15.0) -> str:
        seen.append(config)
        return "pong"

    monkeypatch.setattr(ai_models_service, "probe_model", ok_probe)
    ok_resp = await client.post(f"/api/admin/ai-models/{created['id']}/test", headers=admin_h)
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"ok": True, "message": "连接成功，模型回复：pong"}
    assert seen[-1].api_key == "saved-key"

    async def slow_probe(config: AiModelConfig, timeout: float = 15.0) -> str:
        raise TimeoutError("AI 模型响应超时")

    monkeypatch.setattr(ai_models_service, "probe_model", slow_probe)
    slow_resp = await client.post(f"/api/admin/ai-models/{created['id']}/test", headers=admin_h)
    assert slow_resp.status_code == 200
    assert slow_resp.json()["ok"] is False
    assert "超时" in slow_resp.json()["message"]

    async def bad_probe(config: AiModelConfig, timeout: float = 15.0) -> str:
        raise ai_models_service.AiModelError("无法连接")

    monkeypatch.setattr(ai_models_service, "probe_model", bad_probe)
    bad_resp = await client.post(f"/api/admin/ai-models/{created['id']}/test", headers=admin_h)
    assert bad_resp.json()["ok"] is False
    assert "无法连接" in bad_resp.json()["message"]

    # 表单试连：未保存直接用表单密钥；带 model_id 且密钥留空时复用库里的密钥
    monkeypatch.setattr(ai_models_service, "probe_model", ok_probe)
    probe_body = {
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "api_key": "form-key",
    }
    fresh = await client.post("/api/admin/ai-models/probe", json=probe_body, headers=admin_h)
    assert fresh.status_code == 200
    assert fresh.json()["ok"] is True
    assert seen[-1].api_key == "form-key"

    saved = await client.post(
        "/api/admin/ai-models/probe",
        json={**probe_body, "api_key": "", "model_id": created["id"]},
        headers=admin_h,
    )
    assert saved.json()["ok"] is True
    assert seen[-1].api_key == "saved-key"

    dev = await make_user("dev_probe_ai", "developer")
    denied = await client.post(
        "/api/admin/ai-models/probe",
        json=probe_body,
        headers=_h(create_access_token(dev.id)),
    )
    assert denied.status_code == 403


async def test_deleted_model_clears_active_default(client: AsyncClient, make_user) -> None:
    admin_h = await _admin_headers(make_user, "admin_ai3")
    first = (
        await client.post("/api/admin/ai-models", json=_payload(is_default=True), headers=admin_h)
    ).json()
    second = (
        await client.post(
            "/api/admin/ai-models",
            json=_payload(name="local_second", is_default=False),
            headers=admin_h,
        )
    ).json()
    # 删除非默认不影响第一台的默认状态
    assert (
        await client.delete(f"/api/admin/ai-models/{second['id']}", headers=admin_h)
    ).status_code == 204
    listed = (await client.get("/api/admin/ai-models", headers=admin_h)).json()
    assert [item["id"] for item in listed["items"]] == [first["id"]]
    assert listed["items"][0]["is_default"] is True
