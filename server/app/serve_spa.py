"""同源部署入口：单进程同时提供前端静态资源与 API，无需 nginx。

用法：
    python -m app.serve_spa
或：
    uvicorn app.serve_spa:app --host 0.0.0.0 --port 8080

环境变量：
    PORTAL_DIST  前端构建产物目录，默认 ../apps/portal/dist
    HOST         监听地址，默认 0.0.0.0
    PORT         主端口，默认 8080；单独配置 TLS_CERT/TLS_KEY 时该端口直接走 HTTPS
    HTTPS_PORT   双端口模式：PORT 明文 + 本端口加密（如 PORT=80、HTTPS_PORT=443），留空不启用
    TLS_CERT     PEM 证书链路径
    TLS_KEY      PEM 私钥路径
"""

import asyncio
import os
from pathlib import Path

import uvicorn
from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.main import app

_PORTAL_DIST = Path(os.environ.get("PORTAL_DIST", "../apps/portal/dist")).resolve()

if not (_PORTAL_DIST / "index.html").is_file():
    raise SystemExit(
        f"前端产物不存在：{_PORTAL_DIST / 'index.html'}（请先构建 portal，或用 PORTAL_DIST 指定）"
    )

app.mount("/assets", StaticFiles(directory=_PORTAL_DIST / "assets"), name="portal-assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_fallback(full_path: str) -> FileResponse:
    """静态文件优先，其余路径回退 index.html（支持 BrowserRouter 深链刷新）。"""
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404)
    candidate = (_PORTAL_DIST / full_path).resolve()
    if _PORTAL_DIST in candidate.parents and candidate.is_file():
        return FileResponse(candidate)
    return FileResponse(_PORTAL_DIST / "index.html")


class _SharedExitServer(uvicorn.Server):
    """多端口共用进程：收到退出信号时让所有端口一起优雅关闭。

    uvicorn 每个实例都会注册信号处理器，后注册的会覆盖先注册的；
    各实例共享 peers 列表后，谁收到信号都统一置 should_exit。
    """

    peers: "list[uvicorn.Server]"

    def handle_exit(self, sig, frame):  # noqa: ARG002
        for server in self.peers:
            server.should_exit = True


def _server(port: int, *, cert: str | None = None, key: str | None = None, lifespan: str = "auto"):
    config = uvicorn.Config(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=port,
        ssl_certfile=cert,
        ssl_keyfile=key,
        lifespan=lifespan,
    )
    return _SharedExitServer(config)


async def _serve() -> int:
    http_port = int(os.environ.get("PORT", "8080"))
    https_port = int(os.environ.get("HTTPS_PORT") or 0)
    cert = os.environ.get("TLS_CERT") or None
    key = os.environ.get("TLS_KEY") or None
    tls_ready = bool(cert and key)

    if https_port:
        # 双端口：PORT 明文 + HTTPS_PORT 加密
        servers = [_server(http_port)]
        if tls_ready:
            # 同一个 app 只跑一次 lifespan（角色种子、MCP 会话管理器），第二个端口不再重复启动
            servers.append(_server(https_port, cert=cert, key=key, lifespan="off"))
        else:
            print("[WARN] 配置了 HTTPS_PORT 但缺少 TLS_CERT/TLS_KEY，跳过 HTTPS 监听", flush=True)
    elif tls_ready:
        # 单端口加密（如 PORT=443）：门户与分享页同一地址
        servers = [_server(http_port, cert=cert, key=key)]
    else:
        servers = [_server(http_port)]

    for server in servers:
        server.peers = servers

    results = await asyncio.gather(*(server.serve() for server in servers), return_exceptions=True)
    failed = any(isinstance(r, SystemExit) and r.code not in (0, None) for r in results)
    return 1 if failed else 0


def main() -> None:
    raise SystemExit(asyncio.run(_serve()))


if __name__ == "__main__":
    main()
