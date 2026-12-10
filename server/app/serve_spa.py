"""同源部署入口：单进程同时提供前端静态资源与 API，无需 nginx。

用法：
    python -m app.serve_spa
或：
    uvicorn app.serve_spa:app --host 0.0.0.0 --port 8080

环境变量：
    PORTAL_DIST  前端构建产物目录，默认 ../apps/portal/dist
    HOST/PORT    监听地址与端口，默认 0.0.0.0:8080
    TLS_CERT     PEM 证书链路径；与 TLS_KEY 同时配置时以 HTTPS 启动
    TLS_KEY      PEM 私钥路径
"""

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


def main() -> None:
    uvicorn.run(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8080")),
        ssl_certfile=os.environ.get("TLS_CERT") or None,
        ssl_keyfile=os.environ.get("TLS_KEY") or None,
    )


if __name__ == "__main__":
    main()
