# vibe-bi

AI 原生的内部报表平台：报表工程师用 AI 生成「自包含 HTML + 数据契约」，平台负责校验、托管、上线，并按行级权限给业务用户供数。

> 当前状态：内测。登录为账号密码（管理员预先建号）；正式推广前建议接入企业 OAuth。

## 解决什么问题

- **报表开发不再依赖本地环境**：报表工程师在 Qoder / Claude 里通过 MCP 直接读写云端工作区，不用连 Doris、不用装 dbt、不用传文件；MCP 端点内置在平台 `/mcp`，其他电脑配一个地址 + 令牌请求头即可，不用装 Python 环境。
- **SQL 不出服务端**：浏览器只提交报表 ID、查询 ID 和参数；SQL 保存在平台侧，由网关执行，表级权限由 Doris 只读账号兜底。
- **权限落实到行**：报表按角色与用户属性（如部门 `org_code`）做行级过滤，业务用户只能看到自己该看的数据。

## 核心能力

- 报表即资产：一份 `asset.json`（取数契约）+ 一份自包含 `index.html`，运行在 sandbox iframe 中，通过 `window.vibeQuery` 向平台取数。
- 版本与状态：保存即替换当前版本（已上线无间隙换版）、上线/下线、回滚、软删除；保留最近 N 个版本。
- 行级权限：`viewer` / `developer` / `admin` 三类角色，叠加用户属性过滤。
- 开发通道：MCP 可列出 Doris 表、查看字段、试跑只读 SQL（单语句 + 强制 LIMIT + 审计）。
- 导出：流式 CSV（服务端分批读取，不随行数暴涨内存）。
- 分享：已上线报表可生成免登录只读链接，便于挂到外部目录。
- 审计：登录、查询、权限变更、保存与上下线等关键操作入库。
- 个人令牌：给 MCP 用，权限随持有人账号角色（查看 / 开发 / 管理），可随时撤销。

## 架构

```
AI 编辑器(Qoder/Claude) --MCP /mcp--> 平台 FastAPI --+--> 工作区 API
                                                    |
浏览器 --> 门户(React SPA) --> FastAPI 网关 ---------+--> Doris(只读, MySQL 协议)
                                                    |
                                     元数据库(SQLite / MySQL)
```

| 模块 | 技术 |
|---|---|
| 后端 | Python 3.11+ / FastAPI / SQLAlchemy async / aiomysql |
| 前端 | React 19 / TypeScript / Ant Design 5 / Vite |
| 数据仓库 | Doris（外部既有集群，只读账号） |
| 元数据库 | 开发期 SQLite，生产建议 MySQL 8 |

## 快速开始

前置：Python 3.11+、Node 20+、pnpm；Linux 需先装 `python3-venv`。

```bash
# 后端（项目根目录）
cd server
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ../packages/vibe_mcp -e ".[dev]"
cp .env.example .env             # 按 doc/configuration.md 填写，含 DEV_ADMIN_PASSWORD
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

```bash
# 前端（另开终端，项目根目录）
pnpm install
pnpm --filter @vibe/portal dev   # 门户 http://localhost:5173
```

```bash
# 测试
cd server && python -m pytest -q
pnpm --filter @vibe/portal test
pnpm --filter @vibe/portal build
```

## 角色与权限

| 角色 | 能做什么 |
|---|---|
| viewer | 查看已上线且有权限的报表、筛选、导出 CSV、使用分享链接 |
| developer | 以上全部；新建报表、上传文件、预览、上线/下线/回滚自己的报表；生成 MCP 令牌 |
| admin | 以上全部；用户与角色分配、报表可见范围、审计查询 |

## 文档

| 文档 | 内容 |
|---|---|
| [doc/configuration.md](doc/configuration.md) | 全部环境变量、必填项、MySQL 切换、安全注意 |
| [doc/deploy-test-server.md](doc/deploy-test-server.md) | 单进程同源部署（无 Docker / 无 Nginx） |
| [doc/ai_native_developer_dashboard_platform_architecture_document.md](doc/ai_native_developer_dashboard_platform_architecture_document.md) | 设计文档（部分内容可能滞后于实现，以代码为准） |
| [doc/portal_ui_guidelines.md](doc/portal_ui_guidelines.md) | 门户 UI 规范 |
| [packages/vibe_mcp/README.md](packages/vibe_mcp/README.md) | MCP 远程接入配置与开发流程 |

## 目录结构

```
server/                  FastAPI 服务端（网关、权限、导出、审计）
packages/dbt_connector/  dbt 连接器（可选工具：把 dbt manifest 索引成文档，不参与运行时）
packages/vibe_mcp/       MCP 工具实现（平台内置 /mcp 端点与 stdio 共用）
apps/portal/             平台门户（React + AntD，报表走 sandbox iframe）
apps/devpreview/         本地草稿预览器（读 workspace，自动重载）
reports/                 示例报表与元数据
skill/                   给 AI 的操作手册
private/                 本地业务数据（gitignore，不入库）
```

## 部署

内测推荐单进程同源部署：一个 Python 进程同时托管前端与 API，只开一个端口，无需 Docker 与 Nginx。完整步骤见 [doc/deploy-test-server.md](doc/deploy-test-server.md)。

## 许可证

[MIT](LICENSE)
