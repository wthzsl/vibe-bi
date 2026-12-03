# vibe-bi

AI 原生看板平台：报表工程师用 AI 生成自包含 HTML 报表 + 数据契约 manifest，平台校验、托管、发布并按行级权限供数，业务用户登录消费。

设计文档：[doc/ai_native_developer_dashboard_platform_architecture_document.md](doc/ai_native_developer_dashboard_platform_architecture_document.md)

## 目录结构

```
server/                 FastAPI 服务端（网关、权限、导出、审计）
packages/dbt_connector/ dbt 连接器（manifest 解析 → 白名单/元数据索引）
packages/vibe_mcp/       vibe-mcp 插件（供 AI 编辑器调用平台接口）
apps/portal/            平台门户（React + AntD，报表走 sandbox iframe）
apps/devpreview/        本地开发预览器（读 workspace 草稿文件，自动重载）
reports/                示例报表与元数据（asset.json + index.html + 样例数据）
private/                本地业务数据（真实报表 / 数仓元数据；已被 gitignore，不入库）
skill/                  给 AI 的操作手册
```

## 快速启动

```bash
# 后端
cd server
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"
.venv/Scripts/alembic upgrade head
.venv/Scripts/uvicorn app.main:app --reload --port 8000

# 前端
pnpm install
pnpm --filter @vibe/portal dev        # 门户 http://localhost:5173
node apps/devpreview/server.mjs       # 本地草稿预览（读 server/data/workspace）

# 测试
cd server && .venv/Scripts/python -m pytest -q
pnpm -r build
```

## 配置说明

- `server/.env`：本地配置（含 Doris 只读账号密码，已被 gitignore，不入库）
- `server/.env.example`：配置模板
- `reports/metadata/`：仓库自带通用示例（白名单 / 模型清单），可直接用于本地跑通
- `private/`：本地业务数据目录（真实报表、dbt 元数据快照），已被 gitignore；
  需要使用真实数据时，在 `server/.env` 里把 `REPORTS_ROOT` / `WHITELIST_PATH` / `MODELS_PATH`
  指向 `../private/reports/...`
