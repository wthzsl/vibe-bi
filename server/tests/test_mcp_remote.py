"""MCP 远程端点：/mcp 挂载后可完成握手与列工具，令牌按请求头解析。"""

from __future__ import annotations

import contextlib

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.mcp_gateway import mount_mcp
from vibe_mcp.server import _auth

PROTOCOL_VERSION = "2025-06-18"


class _FakeRequest:
    def __init__(self, headers: dict[str, str], base_url: str) -> None:
        self.headers = headers
        self.base_url = base_url


class _FakeContext:
    def __init__(self, request: _FakeRequest) -> None:
        self.request_context = type("RC", (), {"request": request})()


def test_auth_reads_bearer_from_http_request() -> None:
    ctx = _FakeContext(
        _FakeRequest({"authorization": "Bearer vbt_demo"}, "http://vibe.example:8080/")
    )
    assert _auth(ctx) == ("vbt_demo", "http://vibe.example:8080")


def test_auth_without_bearer_returns_empty_token() -> None:
    ctx = _FakeContext(_FakeRequest({}, "http://vibe.example:8080/"))
    token, base = _auth(ctx)
    assert token == ""
    assert base == "http://vibe.example:8080"


def test_auth_falls_back_to_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VIBE_TOKEN", "vbt_env")
    assert _auth(None)[0] == "vbt_env"


@pytest.fixture()
def mcp_client():
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        async with app.state.mcp_session_manager.run():
            yield

    app = FastAPI(lifespan=lifespan)
    mount_mcp(app)
    with TestClient(app) as client:
        yield client


def _post(client: TestClient, body: dict, token: str | None = "vbt_test") -> dict:
    headers = {"Accept": "application/json, text/event-stream"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    # 不允许跟随重定向：客户端配置的 /mcp 必须直达
    resp = client.post("/mcp", json=body, headers=headers, follow_redirects=False)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_initialize_and_tools_list(mcp_client: TestClient) -> None:
    init = _post(
        mcp_client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
        },
    )
    assert init["result"]["serverInfo"]["name"] == "vibe-bi"

    listed = _post(
        mcp_client,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert {"list_reports", "run_query", "save_version"} <= names
    assert "publish" not in names
    # 上下文参数不能泄露到工具入参 schema
    list_reports = next(t for t in listed["result"]["tools"] if t["name"] == "list_reports")
    assert "ctx" not in list_reports["inputSchema"]["properties"]
