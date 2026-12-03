"""云端工作区与元数据 API 测试：读写权限、文件名白名单、草稿预览、元数据刷新。"""

import json

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.main import app
from app.services.whitelist import get_whitelist

WHITELIST = {"tables": {"ads.ads_sales": ["dt", "dept_id", "amt"]}}

INDEX_HTML = (
    "<html><head><title>demo</title></head>"
    '<body><div id="x"></div>'
    "<script>window.vibeQuery('q_sales', {}).then"
    "(r => {document.getElementById('x').textContent = r.length;});</script>"
    "</body></html>"
)

SAMPLE = {"queries": {"q_sales": [{"dept_id": "D001", "amt": 100}]}}


@pytest.fixture()
def wired(client: AsyncClient, tmp_path, monkeypatch):
    """工作区文件落到临时目录，白名单用测试桩。"""
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path / "workspace"))
    app.dependency_overrides[get_whitelist] = lambda: WHITELIST
    yield client
    app.dependency_overrides.clear()


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _make_dashboard(client: AsyncClient, make_user, username: str, key: str) -> str:
    owner = await make_user(username, "developer")
    token = create_access_token(owner.id)
    resp = await client.post(
        "/api/dashboards",
        json={"report_key": key, "name": "测试看板"},
        headers=_h(token),
    )
    assert resp.status_code == 201
    return token


async def test_workspace_roundtrip(wired: AsyncClient, make_user) -> None:
    token = await _make_dashboard(wired, make_user, "ws_author", "ws_demo")

    listed = await wired.get("/api/workspace", headers=_h(token))
    assert listed.status_code == 200
    keys = [item["report_key"] for item in listed.json()]
    assert "ws_demo" in keys
    assert listed.json()[keys.index("ws_demo")]["files"] == []

    written = await wired.put(
        "/api/workspace/ws_demo/files/index.html",
        json={"content": INDEX_HTML},
        headers=_h(token),
    )
    assert written.status_code == 200

    files = await wired.get("/api/workspace/ws_demo/files", headers=_h(token))
    assert files.status_code == 200
    assert [f["name"] for f in files.json()] == ["index.html"]

    read = await wired.get("/api/workspace/ws_demo/files/index.html", headers=_h(token))
    assert read.status_code == 200
    assert read.json()["content"] == INDEX_HTML


async def test_workspace_write_rejects_unknown_file(wired: AsyncClient, make_user) -> None:
    token = await _make_dashboard(wired, make_user, "ws_badfile", "ws_badfile")
    resp = await wired.put(
        "/api/workspace/ws_badfile/files/evil.py",
        json={"content": "print(1)"},
        headers=_h(token),
    )
    assert resp.status_code == 400
    assert "不允许的文件" in resp.json()["detail"]


async def test_workspace_viewer_cannot_write(wired: AsyncClient, make_user) -> None:
    await _make_dashboard(wired, make_user, "ws_owner2", "ws_viewer")
    viewer = await make_user("ws_viewer_user", "viewer")
    resp = await wired.put(
        "/api/workspace/ws_viewer/files/index.html",
        json={"content": INDEX_HTML},
        headers=_h(create_access_token(viewer.id)),
    )
    assert resp.status_code == 403


async def test_workspace_other_author_cannot_read(wired: AsyncClient, make_user) -> None:
    await _make_dashboard(wired, make_user, "ws_owner3", "ws_other")
    outsider = await make_user("ws_other_author", "developer")
    resp = await wired.get(
        "/api/workspace/ws_other/files", headers=_h(create_access_token(outsider.id))
    )
    assert resp.status_code == 403


async def test_workspace_write_logs_audit(wired: AsyncClient, make_user, db_session) -> None:
    token = await _make_dashboard(wired, make_user, "ws_audit", "ws_audit")
    await wired.put(
        "/api/workspace/ws_audit/files/asset.json",
        json={"content": '{"name": "测试看板"}'},
        headers=_h(token),
    )
    from sqlalchemy import select

    from app.models import AuditLog

    row = await db_session.scalar(select(AuditLog).where(AuditLog.action == "workspace.write_file"))
    assert row is not None
    assert json.loads(row.detail)["file"] == "asset.json"


async def test_preview_injects_sample_data(wired: AsyncClient, make_user) -> None:
    token = await _make_dashboard(wired, make_user, "ws_prev", "ws_prev")
    await wired.put(
        "/api/workspace/ws_prev/files/index.html", json={"content": INDEX_HTML}, headers=_h(token)
    )
    await wired.put(
        "/api/workspace/ws_prev/files/sample_data.json",
        json={"content": json.dumps(SAMPLE, ensure_ascii=False)},
        headers=_h(token),
    )

    resp = await wired.get("/api/workspace/ws_prev/preview", headers=_h(token))
    assert resp.status_code == 200
    html = resp.text
    assert "window.vibeQuery" in html
    assert "D001" in html  # 样例数据已注入
    assert "window.vibeQuery('q_sales'" in html  # 原页面脚本保留


async def test_preview_missing_html_returns_404(wired: AsyncClient, make_user) -> None:
    token = await _make_dashboard(wired, make_user, "ws_noh", "ws_noh")
    resp = await wired.get("/api/workspace/ws_noh/preview", headers=_h(token))
    assert resp.status_code == 404


async def test_preview_query_token(wired: AsyncClient, make_user) -> None:
    token = await _make_dashboard(wired, make_user, "ws_qt", "ws_qt")
    await wired.put(
        "/api/workspace/ws_qt/files/index.html", json={"content": INDEX_HTML}, headers=_h(token)
    )
    resp = await wired.get(f"/api/workspace/ws_qt/preview?token={token}")
    assert resp.status_code == 200
    assert "window.vibeQuery" in resp.text

    bad = await wired.get("/api/workspace/ws_qt/preview?token=not-a-token")
    assert bad.status_code == 401


async def test_metadata_whitelist_and_models(wired: AsyncClient, make_user) -> None:
    dev = await make_user("meta_dev", "developer")
    token = create_access_token(dev.id)

    wl = await wired.get("/api/metadata/whitelist", headers=_h(token))
    assert wl.status_code == 200
    assert wl.json()["tables"]["ads.ads_sales"] == ["dt", "dept_id", "amt"]

    models = await wired.get("/api/metadata/models", headers=_h(token))
    # models.json 真实文件存在（仓库自带），200 或 503（文件缺失）均可接受
    assert models.status_code in (200, 503)


async def test_metadata_viewer_forbidden(wired: AsyncClient, make_user) -> None:
    viewer = await make_user("meta_viewer", "viewer")
    resp = await wired.get("/api/metadata/whitelist", headers=_h(create_access_token(viewer.id)))
    assert resp.status_code == 403


async def test_metadata_refresh_admin_only(wired: AsyncClient, make_user, monkeypatch) -> None:
    calls: list[tuple] = []

    def fake_run_index(dbt_path, tags, out_dir):
        calls.append((dbt_path, tags, out_dir))
        return {"models": 1, "tables": 1, "version": 1, "has_changes": False}

    monkeypatch.setattr("dbt_connector.cli.run_index", fake_run_index)

    dev = await make_user("refresh_dev", "developer")
    forbidden = await wired.post("/api/metadata/refresh", headers=_h(create_access_token(dev.id)))
    assert forbidden.status_code == 403
    assert calls == []

    admin = await make_user("refresh_admin", "admin")
    ok = await wired.post("/api/metadata/refresh", headers=_h(create_access_token(admin.id)))
    assert ok.status_code == 200
    assert ok.json()["models"] == 1
    assert len(calls) == 1
