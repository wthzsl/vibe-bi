"""FastAPI 应用入口。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    admin,
    ai_models,
    assets,
    auth,
    connections,
    dashboards,
    dev,
    groups,
    insight,
    performance,
    query,
    shares,
    sso_diag,
    tokens,
    users,
    workspace,
)
from app.core.config import cors_origin_list, get_settings
from app.core.db import SessionLocal
from app.core.seed import ensure_dev_admin, ensure_seed_roles, ensure_single_role
from app.mcp_gateway import mount_mcp
from app.services.connections import ensure_default_connection


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时幂等写入内置角色；未跑迁移时不阻塞启动（由健康检查暴露问题）
    try:
        settings = get_settings()
        async with SessionLocal() as db:
            await ensure_seed_roles(db)
            if settings.seed_dev_admin:
                await ensure_dev_admin(db, settings.dev_admin_username, settings.dev_admin_password)
                if not settings.dev_admin_password:
                    print(
                        "[WARN] SEED_DEV_ADMIN 已开启但 DEV_ADMIN_PASSWORD 为空，"
                        f"开发管理员 {settings.dev_admin_username} 尚未设置密码，无法登录"
                    )
            await ensure_single_role(db)
            await ensure_default_connection(db, settings)
    except Exception as exc:  # noqa: BLE001 - 启动阶段记录后继续
        print(f"[WARN] 角色种子写入失败（请确认已执行 alembic upgrade head）: {exc}")
    # MCP 走无状态 Streamable HTTP，会话管理器仍要在进程生命周期内运行
    async with app.state.mcp_session_manager.run():
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="AI 原生看板平台服务端",
        lifespan=lifespan,
    )

    # 浏览器端（门户 5173 / 预览 5174）跨域；生产由 CORS_ORIGINS 指定正式域名
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origin_list(settings),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(tokens.router)
    app.include_router(admin.router)
    app.include_router(groups.router)
    app.include_router(groups.admin_router)
    app.include_router(connections.router)
    app.include_router(ai_models.router)
    app.include_router(performance.router)
    app.include_router(sso_diag.router)
    app.include_router(dashboards.router)
    app.include_router(shares.router)
    app.include_router(assets.router)
    app.include_router(workspace.router)
    app.include_router(dev.router)
    app.include_router(query.router)
    app.include_router(insight.router)

    # AI 编辑器远程接入口：同一地址 /mcp，令牌走请求头，服务所有终端
    mount_mcp(app)

    @app.get("/api/health")
    async def health() -> dict:
        """健康检查：部署探针与单测用。"""
        return {"status": "ok", "app": settings.app_name}

    return app


app = create_app()
