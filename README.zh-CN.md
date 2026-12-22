# Vibe-BI

**面向数据仓库的 AI 原生 BI。** 没有拖拽设计器，只有可交付的报表资产：Agent 直接输出自包含的 HTML 报表；平台负责 SQL 治理、行级权限、版本管理与审计，让每一次生成都能审核、回滚、安全上线。

[English](README.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-0a6cf5.svg)](LICENSE)
[![Status: Beta](https://img.shields.io/badge/Status-Beta-f59e0b.svg)](#当前状态)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab.svg)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-087ea4.svg)](https://react.dev/)
[![MCP native](https://img.shields.io/badge/MCP-native-0a6cf5.svg)](packages/vibe_mcp/README.md)

![Vibe-BI 总览](doc/assets/cover.svg)

## 为什么选 Vibe-BI

BI 团队的日常，大多耗在同一个循环里：接需求、写 SQL、拖设计器、拼图表、交付，改一版再重来一遍。

Vibe-BI 改变了「谁来建报表」，也砍掉了「拖设计器」这一步：报表由 AI 直接写成代码资产，平台负责守住生产环境的全部护栏。

- **没有设计器，版式不设限。** 开发者只需在 Qoder、Claude 或任意 MCP 客户端里描述需求，Agent 会直接向平台工作区写入两个文件：数据契约 `asset.json` 与自包含页面 `index.html`。不必再学拖拽组件库，明细表、合并单元格、任意自定义交互与可视化，都能直接用代码实现。
- **AI 负责建，平台负责管。** 校验、沙箱预览、上线、版本与回滚全部由平台接管——AI 生成的结果必须过这一关，才能进入生产环境。
- **SQL 不出服务端。** 浏览器只提交报表 ID、查询 ID 和参数；SQL 保存在平台侧并由网关统一执行，表级权限则由数仓只读账号兜底。
- **权限精确到行。** 每次查询都会按查看者角色与用户属性（如部门）自动过滤，确保业务用户只看到自己有权查看的数据。
- **报表是资产，不是截图。** 每张报表都像生产代码一样被管理：支持版本化、上线、回滚、链接分享与审计；AI 的每一次改动都留痕可查、随时可退。

## 工作方式

![Vibe-BI 架构](doc/assets/architecture.svg)

1. **创作** — AI Agent 用个人令牌连接平台内置的 `/mcp` 端点，探索数仓结构、试跑只读 SQL，并把报表资产写入工作区；开发者也可以在浏览器门户中上传与预览。
2. **上线** — 平台校验资产，在沙箱 iframe 中预览，并无间隙替换线上版本；历史版本保留，随时可回滚。
3. **消费** — 业务用户在门户目录中打开报表、筛选、导出 CSV。每次查询都经过网关：应用行级过滤并写入审计。

## 界面预览

![Vibe-BI 门户](doc/assets/preview.svg)

*示意图，已按门户真实布局重绘；报表名与数值均为合成示例数据。*

## 核心能力

- **报表即资产** — 一份 `asset.json`（取数契约）+ 一份自包含 `index.html`，运行在沙箱 iframe 中，通过 `window.vibeQuery` 取数。
- **MCP 原生开发** — 平台内置 `/mcp` 端点，任意 MCP 兼容客户端都能列表、看字段、试跑只读 SQL（单语句、强制 `LIMIT`、全程审计），不用本地 Python、数仓凭据或传文件。
- **安全 SQL 网关** — 参数化查询在服务端执行，浏览器拿不到 SQL 文本。
- **行级权限** — `viewer` / `developer` / `admin` 三类角色，叠加用户属性过滤。
- **版本与生命周期** — 保存即替换线上版本（无间隙换版）、上线/下线、回滚、软删除，保留最近 N 个版本。
- **流式 CSV 导出** — 服务端分批读取，内存不随行数暴涨。
- **只读分享链接** — 已上线报表可生成免登录链接，便于挂到外部目录。
- **审计日志** — 登录、查询、权限变更、保存与上下线等关键操作入库并可查询。
- **个人令牌** — 权限随持有人账号角色，可随时撤销。
- **门户** — 报表目录、收藏夹、使用记录与搜索。

## 技术栈

| 模块 | 技术 |
|---|---|
| 后端 | Python 3.11+ / FastAPI / SQLAlchemy async / aiomysql |
| 前端 | React 19 / TypeScript / Ant Design 5 / Vite |
| 数据仓库 | Apache Doris（既有集群，只读账号） |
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
| developer | 以上全部；新建报表、上传文件、预览、上线/下线/回滚自己的报表；签发 MCP 令牌 |
| admin | 以上全部；用户与角色分配、报表可见范围、审计日志查询 |

## 商业化与企业版

Vibe-BI 核心基于 [MIT](LICENSE) 开源，可免费自托管、修改并用于商业场景（含企业内部使用）。需要超出社区版的保障时，可联系维护者获取以下商业服务：

| 需求 | 合作内容 |
|---|---|
| 企业身份集成 | 对接企业 IdP 的 SSO（OAuth2 / OIDC、企业微信等） |
| 数据仓库适配 | Apache Doris 之外的数据源连接器（MySQL、PostgreSQL 等） |
| 生产化部署 | 架构评审、高可用方案、升级与迁移支持 |
| 托管式支持 | SLA 保障支持、定制开发、功能共建、培训 |

商业合作、企业授权或伙伴咨询：在 GitHub 提 Issue / Discussion，或通过维护者 GitHub 主页联系。

## 文档

| 文档 | 内容 |
|---|---|
| [doc/product-manual.md](doc/product-manual.md) | 产品说明书：定位、核心能力、权限模型、适用边界 |
| [doc/configuration.md](doc/configuration.md) | 全部环境变量、必填项、MySQL 切换、安全注意 |
| [doc/deploy-test-server.md](doc/deploy-test-server.md) | 单进程同源部署（无 Docker / 无 Nginx） |
| [doc/ai_native_developer_dashboard_platform_architecture_document.md](doc/ai_native_developer_dashboard_platform_architecture_document.md) | 设计文档（部分内容可能滞后于实现，以代码为准） |
| [doc/portal_ui_guidelines.md](doc/portal_ui_guidelines.md) | 门户 UI 规范 |
| [packages/vibe_mcp/README.md](packages/vibe_mcp/README.md) | MCP 远程接入配置与开发流程 |

## 目录结构

```
server/                  FastAPI 服务端（网关、权限、导出、审计）
packages/dbt_connector/  dbt 连接器（可选工具，不参与运行时）
packages/vibe_mcp/       MCP 工具实现（/mcp 端点与 stdio 共用）
apps/portal/             平台门户（React + AntD，报表走沙箱 iframe）
apps/devpreview/         本地草稿预览器（监听 workspace 自动重载）
reports/                 示例报表与元数据
skill/                   给 AI Agent 的操作手册
private/                 本地业务数据（gitignore，不入库）
```

## 部署

内测推荐单进程同源部署：一个 Python 进程同时托管前端与 API，只开一个端口，无需 Docker 与 Nginx。完整步骤见 [doc/deploy-test-server.md](doc/deploy-test-server.md)。

## 当前状态

内测（Beta）。默认支持本地账号密码登录；正式全员推广前建议接入企业 OAuth / SSO，可作为商业服务对接。

## 许可证

[MIT](LICENSE)
