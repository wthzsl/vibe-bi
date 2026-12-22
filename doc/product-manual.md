# Vibe-BI 产品说明书

**版本** Beta（v0.1.x） · **更新** 2026-12 · **许可证** [MIT](../LICENSE)

## 1. 产品定位

**没有拖拽设计器，只有可交付的报表资产。**

Vibe-BI 是面向数据仓库的 AI 原生 BI 平台。它将报表从"设计器里的黑盒配置"转化为可版本化、可审核的代码资产：

- **`asset.json`（数据契约）**：声明数据源、查询 SQL、参数、行级过滤映射、导出与点评配置，不包含任何业务数据。
- **`index.html`（自包含页面）**：承载版式与交互逻辑；运行时仅通过 `window.vibeQuery(queryId, params)` 向平台请求数据，不直连数据库，也不暴露 SQL。

AI Agent 根据需求生成这两个文件；平台负责校验、SQL 治理、权限注入、版本管理与审计，兼顾交付效率与上线确定性。

## 2. 核心价值与取舍

传统 BI 的瓶颈在于"工具绑定流程"：需求变更往往意味着回到设计器重新拼装，复杂版式受限，且改版历史难追溯。

Vibe-BI 用 **"自然语言描述 → AI 写资产 → 平台校验与发布"** 替代这一循环：

| 维度 | 传统 BI | Vibe-BI |
| --- | --- | --- |
| 制作方式 | 先学设计器，再拖组件 | 描述需求，由 AI 生成 `asset.json` 与 `index.html` |
| 版式能力 | 受限于组件库 | 代码级自由度，支持明细表、合并单元格与自定义交互 |
| 变更与追溯 | 改动靠备份恢复，看不出改了什么 | 保存即新版本，支持上线、回滚与全程审计 |

## 3. 核心能力

### 创作与交付

- **代码化资产与 MCP 接入**：内置 `/mcp`（Streamable HTTP）端点，支持 Qoder、Claude 等客户端直接探表、试跑只读 SQL、读写文件与保存版本。
- **本地与联调闭环**：支持"本地预览器快速迭代 + 平台网关验口径"，发布前经沙箱 `iframe` 预览，确认后上线。
- **门户与协作**：提供目录、收藏、搜索、使用记录、可见范围控制与负责人转让。

### 数据与治理

- **连接管理**：支持 Apache Doris、Oracle 12c+（只读账号），按连接名绑定查询并测试连通性。
- **服务端 SQL 网关**：SQL 留存服务端并参数化执行，强制只读、单条与行数限制，浏览器不可见。
- **流式导出与分享**：服务端分批导出 CSV（带当前筛选）；已上线报表可生成免登录只读链接。
- **报表 AI 点评**：基于 `insights` 配置的汇总查询与口径说明，按当前筛选生成解读（支持缓存与兼容 OpenAI 接口的本地模型）。

### 生命周期与审计

- **版本快照**：保存即无间隙换版，支持上线、下线、回滚与软删除；默认保留最近 5 个版本快照（可配置）。
- **全程审计**：登录、查询、保存、上下线、权限变更与令牌撤销均留痕可查。

## 4. 标准工作流

1. **生成**：开发者通过 MCP 让 Agent 探查表结构与口径、试跑 SQL 并写入 `asset.json` 与 `index.html`（亦可在门户上传）。
2. **校验与发布**：平台执行静态与安全校验，在沙箱预览；开发者在门户点击「上线」后对外生效。
3. **消费**：业务用户在门户筛选、查看或导出 CSV；所有取数均经网关执行行级过滤与审计。

## 5. 资产规范与准入校验

每张报表对应 `reports/<报表id>/` 目录，核心为 `asset.json` 与 `index.html`。

### `asset.json` 关键字段

- `name`：全平台唯一名称（不含已删除报表）
- `models`：引用的完整表名列表（`库名.表名`），须覆盖 SQL 中出现的表
- `queries`：查询定义（`sql`、`params`、`cache_ttl`、`connection?`），支持 `{{param}}` 参数与 `{{row_filter:字段}}` 占位符
- `row_filters`：行级字段与用户属性映射（如 `dept` ↔ `user.attribute.dept`）
- `export`：导出开关、可导出查询与表头映射
- `insights`：AI 点评汇总 SQL（最多 50 行送检）与字段口径说明

### 上传强制校验（不通过即拒绝）

- 仅允许单条只读 SQL，拒绝 DML/DDL。
- `index.html` 自包含、无内嵌数据与 SQL，仅通过 `window.vibeQuery` 取数。
- 禁止未加白的外部域名引用。
- SQL 引用表须在 `models` 声明范围内，且受只读账号权限约束。
- 受控查询须包含 `{{row_filter:字段}}`，由服务端注入过滤条件。

## 6. 权限与安全模型

| 角色 | 核心权限 |
| --- | --- |
| `viewer` | 查看已授权上线报表、筛选、导出 CSV、访问分享链接 |
| `developer` | 含 `viewer`；新建/上传/预览、管理自有报表上下线与回滚、转让负责人、签发 MCP 令牌 |
| `admin` | 含 `developer`；用户与角色分配、可见范围、连接与模型配置、审计查询 |

四层防护边界：

- **表级**：数仓只读账号兜底。
- **行级**：按角色与用户属性在服务端注入过滤。
- **报表级**：可见范围控制（默认仅开发者与管理员可见）。
- **操作级**：关键变更与令牌撤销实时生效并审计。

> **分享链接风险提示**：免登录只读链接按创建者身份取数，**不执行行级过滤**，也不提供 AI 点评；严禁用于含敏感数据的报表。

## 7. MCP 工具集参考

接入只需配置 `/mcp` 地址与个人令牌（权限随账号角色）：

- 资产与文件：`create_report`、`list_reports`、`list_files`、`read_file`、`write_file`、`save_version`、`preview_url`
- 元数据与试跑：`list_connections`、`list_tables`、`describe_table`、`run_query`（单条、强制 `LIMIT`、审计）

## 8. 部署与架构

- **技术栈**：后端 Python 3.11+ / FastAPI / SQLAlchemy async；前端 React 19 / TypeScript / Ant Design 5 / Vite；元数据开发用 SQLite，生产建议 MySQL 8。
- **部署形态**：推荐单进程同源托管（单端口，无需 Docker/Nginx，见 [deploy-test-server.md](deploy-test-server.md)）；亦支持前后端分离与跨域配置（见 [configuration.md](configuration.md)）。

## 9. 适用场景与边界

- **适用**：以数据/IT 团队承接为主的组织、复杂版式与定制交互报表、内网化与本地模型诉求。
- **有意不做与暂未覆盖**：拖拽式自助分析设计器（走 AI 生成代码资产路线）、数据填报模块、大屏全屏投放入口（大屏页面本身可由 AI 直接产出）、Doris/Oracle 以外的内置连接器、默认开启的企业 SSO（本地账号密码登录为主）。

Beta 阶段契约与接口可能调整，建议先小范围试点再推广。

## 10. 开源与商业支持

核心代码采用 MIT 协议，支持免费自托管、修改与商用。企业级扩展（SSO 对接、额外数据源连接器、架构评审/高可用/迁移、SLA 与定制开发）可通过 GitHub Issue、Discussion 或维护者主页联系。

## 11. 相关文档

| 文档 | 说明 |
| --- | --- |
| [README](../README.zh-CN.md) | 项目总览与快速开始 |
| [configuration.md](configuration.md) | 环境变量、MySQL 切换与安全配置 |
| [deploy-test-server.md](deploy-test-server.md) | 单进程同源部署指南 |
| [packages/vibe_mcp/README.md](../packages/vibe_mcp/README.md) | MCP 配置与开发流程 |
| [skill/SKILL.md](../skill/SKILL.md) | AI Agent 报表开发规范 |
| [ai_native_developer_dashboard_platform_architecture_document.md](ai_native_developer_dashboard_platform_architecture_document.md) | 架构设计文档（以代码实现为准） |
