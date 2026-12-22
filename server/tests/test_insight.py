"""AI 点评：汇总数据 + 口径 → 模型；行级权限、LIMIT 收紧、缓存、审计与错误映射。"""

import json
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api import insight as insight_api
from app.api.query import get_dashboard_store
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models import AiModel, AuditLog, QueryLog, UserAttribute
from app.services import ai_models as ai_models_service
from app.services.ai_models import AiModelError
from app.services.dashboard_store import FileDashboardStore
from app.services.gateway import FakeGateway, get_gateway

REPORT_ID = "insight_demo"

DASHBOARD = {
    "id": REPORT_ID,
    "name": "示例经营报表",
    "queries": {
        "q_sum": {
            "sql": (
                "SELECT dept_id, SUM(amt) AS total FROM ads.example_sales "
                "WHERE {{row_filter:dept_id}} AND dt >= {{start}} GROUP BY dept_id"
            ),
            "params": ["start"],
            "cache_ttl": 0,
        },
        "q_plain": {
            "sql": "SELECT dept_id FROM ads.example_sales WHERE {{row_filter:dept_id}}",
            "params": [],
            "cache_ttl": 0,
        },
    },
    "row_filters": [{"field": "dept_id", "source": "user.attribute.dept_id"}],
    "insights": {
        "query": "q_sum",
        "description": "total 为示例销售额合计，关注部门间差异与环比变化。",
        "title": "经营点评",
    },
}


@pytest.fixture()
def fake_gateway() -> FakeGateway:
    return FakeGateway(rows=[{"dept_id": "D001", "total": 120}])


@pytest.fixture()
def wired_client(client: AsyncClient, tmp_path: Path, fake_gateway: FakeGateway):
    report_dir = tmp_path / REPORT_ID
    report_dir.mkdir()
    (report_dir / "dashboard.json").write_text(
        json.dumps(DASHBOARD, ensure_ascii=False), encoding="utf-8"
    )
    app.dependency_overrides[get_dashboard_store] = lambda: FileDashboardStore(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: fake_gateway
    insight_api._insight_cache.clear()
    yield client
    insight_api._insight_cache.clear()


async def _add_model(db_session, **overrides) -> AiModel:
    row = AiModel(
        name=overrides.pop("name", "local_qwen"),
        base_url=overrides.pop("base_url", "http://127.0.0.1:11434/v1"),
        model=overrides.pop("model", "qwen2.5:7b"),
        api_key_encrypted=overrides.pop("api_key_encrypted", ""),
        is_default=overrides.pop("is_default", True),
        enabled=overrides.pop("enabled", True),
    )
    db_session.add(row)
    await db_session.commit()
    return row


async def _viewer(make_user, db_session) -> tuple:
    user = await make_user("viewer_insight", "viewer")
    db_session.add(UserAttribute(user_id=user.id, attr_key="dept_id", attr_value="D001"))
    await db_session.commit()
    return user, {"Authorization": f"Bearer {create_access_token(user.id)}"}


async def test_insight_generates_with_permissions_and_caches(
    wired_client: AsyncClient,
    fake_gateway: FakeGateway,
    make_user,
    db_session,
    monkeypatch,
) -> None:
    user, headers = await _viewer(make_user, db_session)
    await _add_model(db_session)
    calls: list[tuple] = []

    async def fake_chat(config, messages, *, max_tokens=512, timeout=None) -> str:
        calls.append((config, messages, max_tokens))
        return "示例点评：D001 合计 120，本期无异常。"

    monkeypatch.setattr(ai_models_service, "chat_completion", fake_chat)

    payload = {"report_id": REPORT_ID, "params": {"start": "2026-10-01"}}
    first = await wired_client.post("/api/insight", json=payload, headers=headers)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["text"] == "示例点评：D001 合计 120，本期无异常。"
    assert body["model"] == "qwen2.5:7b"
    assert body["cache_hit"] is False
    assert len(calls) == 1

    config, messages, max_tokens = calls[0]
    assert config.model == "qwen2.5:7b"
    assert max_tokens == 512
    system_text = messages[0]["content"]
    user_text = messages[1]["content"]
    assert "数据分析" in system_text
    assert "示例经营报表" in user_text
    assert "关注部门间差异与环比变化" in user_text
    assert "2026-10-01" in user_text
    assert "D001" in user_text

    # 点评查询走同一网关：行级过滤 + LIMIT 收紧到 insight_max_rows + 审计记在查看者名下
    sql, params = fake_gateway.calls[-1]
    assert "dept_id IN (%s)" in sql
    assert params == ("D001", "2026-10-01")
    assert sql.endswith(f"LIMIT {get_settings().insight_max_rows}")

    logs = (await db_session.scalars(select(QueryLog))).all()
    assert len(logs) == 1
    assert logs[0].query_id == "q_sum"
    assert logs[0].user_id == user.id

    audits = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "ai_insight.generate"))
    ).all()
    assert len(audits) == 1
    assert audits[0].user_id == user.id
    assert audits[0].target == REPORT_ID
    detail = json.loads(audits[0].detail)
    assert detail["model"] == "local_qwen"
    assert detail["rows"] == 1

    # 同参数再请求：命中点评文字缓存，不再调模型
    second = await wired_client.post("/api/insight", json=payload, headers=headers)
    assert second.status_code == 200
    assert second.json()["cache_hit"] is True
    assert second.json()["text"] == body["text"]
    assert len(calls) == 1

    # 换筛选参数：缓存键不同，重新生成
    changed = await wired_client.post(
        "/api/insight",
        json={"report_id": REPORT_ID, "params": {"start": "2026-11-01"}},
        headers=headers,
    )
    assert changed.status_code == 200
    assert changed.json()["cache_hit"] is False
    assert len(calls) == 2


async def test_insight_empty_rows_skips_model(
    wired_client: AsyncClient,
    fake_gateway: FakeGateway,
    make_user,
    db_session,
    monkeypatch,
) -> None:
    fake_gateway.rows = []
    fake_gateway.columns = ["dept_id", "total"]
    _, headers = await _viewer(make_user, db_session)
    await _add_model(db_session)

    called = False

    async def fake_chat(*args, **kwargs) -> str:
        nonlocal called
        called = True
        return "不应被调用"

    monkeypatch.setattr(ai_models_service, "chat_completion", fake_chat)
    resp = await wired_client.post(
        "/api/insight",
        json={"report_id": REPORT_ID, "params": {"start": "2026-10-01"}},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["text"] == insight_api.EMPTY_DATA_TEXT
    assert called is False


async def test_insight_requires_config_and_active_model(
    wired_client: AsyncClient, make_user, db_session
) -> None:
    _, headers = await _viewer(make_user, db_session)

    # 尚未配置模型
    missing = await wired_client.post(
        "/api/insight",
        json={"report_id": REPORT_ID, "params": {"start": "2026-10-01"}},
        headers=headers,
    )
    assert missing.status_code == 400
    assert "尚未配置可用的 AI 模型" in missing.json()["detail"]

    # 默认模型被停用 → 视为未配置
    model = await _add_model(db_session, enabled=False)
    disabled = await wired_client.post(
        "/api/insight",
        json={"report_id": REPORT_ID, "params": {"start": "2026-10-01"}},
        headers=headers,
    )
    assert disabled.status_code == 400

    # 启用后报表未配置 insights → 404
    model.enabled = True
    await db_session.commit()
    no_insight = await wired_client.post(
        "/api/insight",
        json={"report_id": "no_such_report", "params": {}},
        headers=headers,
    )
    assert no_insight.status_code == 404


async def test_insight_report_without_config_returns_404(
    wired_client: AsyncClient, tmp_path: Path, make_user, db_session
) -> None:
    plain = dict(DASHBOARD)
    plain.pop("insights")
    plain["id"] = "plain_demo"
    report_dir = tmp_path / "plain_demo"
    report_dir.mkdir()
    (report_dir / "dashboard.json").write_text(
        json.dumps(plain, ensure_ascii=False), encoding="utf-8"
    )
    _, headers = await _viewer(make_user, db_session)
    await _add_model(db_session)
    resp = await wired_client.post(
        "/api/insight",
        json={"report_id": "plain_demo", "params": {"start": "2026-10-01"}},
        headers=headers,
    )
    assert resp.status_code == 404
    assert "未配置 AI 点评" in resp.json()["detail"]


async def test_insight_maps_model_errors(
    wired_client: AsyncClient, make_user, db_session, monkeypatch
) -> None:
    _, headers = await _viewer(make_user, db_session)
    await _add_model(db_session)
    payload = {"report_id": REPORT_ID, "params": {"start": "2026-10-01"}}

    async def slow_chat(*args, **kwargs) -> str:
        raise TimeoutError("AI 模型响应超时")

    monkeypatch.setattr(ai_models_service, "chat_completion", slow_chat)
    timeout = await wired_client.post("/api/insight", json=payload, headers=headers)
    assert timeout.status_code == 504
    assert "超时" in timeout.json()["detail"]

    async def broken_chat(*args, **kwargs) -> str:
        raise AiModelError("AI 模型返回错误（HTTP 500）：internal")

    monkeypatch.setattr(ai_models_service, "chat_completion", broken_chat)
    broken = await wired_client.post("/api/insight", json=payload, headers=headers)
    assert broken.status_code == 502
    assert "AI 点评生成失败" in broken.json()["detail"]


def test_truncate_rows_limits_count_and_chars() -> None:
    rows = [{"dept_id": f"D{i:03d}", "total": i} for i in range(80)]
    kept, note = insight_api._truncate_rows(rows, 50)
    assert len(kept) == 50
    assert "仅提供前 50 行" in note

    big_rows = [
        {"dept_id": "D001", "memo": "x" * 3000},
        {"dept_id": "D002", "memo": "x" * 3000},
        {"dept_id": "D003", "memo": "x" * 3000},
    ]
    kept_big, note_big = insight_api._truncate_rows(big_rows, 50)
    assert len(kept_big) == 1
    assert "仅提供前 1 行" in note_big
