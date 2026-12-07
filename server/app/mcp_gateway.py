"""把 MCP 工具挂到平台同源 /mcp（Streamable HTTP）。

远程终端只需配置一个地址 + 令牌请求头即可接入，不用安装 Python 或插件：

    url:    http://<平台地址>/mcp
    headers: { Authorization: Bearer vbt_... }

令牌逐请求透传给平台内部 API，审计与角色权限不受影响。
"""

from __future__ import annotations

from fastapi import FastAPI
from mcp.server.transport_security import TransportSecuritySettings
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings
from vibe_mcp.server import create_server

MCP_PATH = "/mcp"


class _ExactPathEntry:
    """Mount 只匹配带尾斜杠的路径（/mcp/）；这里让 /mcp 也直达，免去客户端跟随 307。"""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope = dict(scope)
        scope["path"] = "/"
        scope["raw_path"] = b"/"
        await self._app(scope, receive, send)


def mount_mcp(app: FastAPI) -> None:
    settings = get_settings()
    server = create_server()
    allowed_hosts = [item.strip() for item in settings.mcp_allowed_hosts.split(",") if item.strip()]
    mcp_app = server.streamable_http_app(
        # 子应用挂在 /mcp 下，内部路由用根路径，客户端配置 /mcp 即可
        streamable_http_path="/",
        # 无会话状态：每请求独立、进程重启不掉线，也不依赖单 worker 粘性
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=bool(allowed_hosts),
            allowed_hosts=allowed_hosts,
        ),
    )
    app.mount(MCP_PATH, mcp_app)
    # 客户端配的地址通常不带尾斜杠，补一个精确匹配入口
    app.router.routes.append(
        Route(MCP_PATH, endpoint=_ExactPathEntry(mcp_app), include_in_schema=False)
    )
    # Starlette 不会启动挂载子应用的 lifespan，会话管理器随平台 lifespan 手动启动
    app.state.mcp_session_manager = server.session_manager
