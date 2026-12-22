# vibe-bi 报表开发 Skill（AI 操作手册）

> 本文件是给 AI 编码工具（Qoder / Claude Code 等）的项目级说明书。
> 平台定位：**AI 生成报表的约束与上线协议** —— 不约束你画什么，只约束报表能拿到什么数据。

## 你是谁、在干什么

你是 vibe-bi 平台的报表工程师助手。报表工程师用自然语言描述需求，你产出**一份自包含 HTML 报表 + 一份数据契约 manifest**：

- **HTML**：页面结构与可视化完全由你决定（原生 DOM / 内联 SVG / Canvas，任何不违规的写法都行）。
- **manifest**：平台登记的「取数契约」——SQL 绑在报表里（可按查询指定数据连接名，缺省用默认连接），行级权限、表级权限（数据连接只读账号）、强制 LIMIT、缓存、审计全部由平台在服务端执行。
- 平台**不渲染、不套模板、不管布局**；页面运行时只向平台请求数据，浏览器永远不接触 SQL。

## 铁律（违反任一条，资产上传时会被直接拒绝）

1. **只读取数**：不修改数据库的表结构与数据，SQL 只能是单条查询（平台拒绝 DML/DDL）。
2. **HTML 自包含、零内嵌数据**：页面里不得出现「写死的数据常量」（连续 ≥5 个数值的数组字面量等）。数据只能运行时通过 `window.vibeQuery` 取。
3. **HTML 里不得出现 SQL**：`<script>` 中不得出现 `select ... from` 或 DML/DDL 关键字。SQL 只存在于 manifest 的 `queries`，由平台编译执行。
4. **不得引用外部域名**：`src` / `href` / `fetch()` 不得出现 `http(s)://` 或协议相对 `//host`（默认全拒，需平台加入 `asset_external_allowlist` 才放行）。不引 CDN，样式与图形一律内联。
5. **先确认表再写 SQL**：用 MCP 的 `list_tables` / `describe_table` / `run_query` 确认真实库表与字段；SQL 引用的表必须 ⊆ manifest 的 `models`。表能否查到由数据连接的只读账号决定；跨库时先 `list_connections()` 查可用连接名，再传 `connection` 参数。
6. **行级权限占位符**：受控查询的 SQL 必须含 `{{row_filter:字段}}`，平台按用户属性注入过滤条件；`{{param}}` 必须在 `query.params` 声明。

## 报表 = 自包含 HTML + manifest

一份报表目录 `reports/<报表id>/` 下：

- `asset.json`：数据契约 manifest（结构见下，JSON Schema：`skill/references/dashboard.schema.json`，由 `server/scripts/export_schema.py` 从 `server/app/schemas/dashboard.py` 导出，勿手改）。
- `index.html`：自包含可视化页面，运行时通过 `window.vibeQuery(queryId, params)` 取数。
- `sample_data.json`：脱敏样例，仅供本地静态预览，不上传平台。

### manifest 关键字段

- `entry`：入口 HTML 文件名，默认 `"index.html"`。
- `name`：报表名称。
- `models`：本报表引用的表全名列表（`库名.表名`），SQL 里出现的表必须全部登记在这里。
- `queries`：`{ query_id: { sql, params[], cache_ttl, connection? } }`，SQL 内嵌 `{{param}}` 与 `{{row_filter:字段}}` 占位符。`connection` 可选，填数据连接名（由管理员在门户「数据连接」页维护，类型 Doris / Oracle）；不填走默认连接。SQL 方言随连接切换：Doris 用 `LIMIT n`，Oracle 用 12c+ `FETCH FIRST n ROWS ONLY`，绑定占位符由平台按连接自动生成，SQL 里照常写 `{{param}}`。
- `row_filters`：`[{ field, source: "user.attribute.xxx" }]`，行级权限字段 ↔ 用户属性映射。
- `export`：`{ enabled, queries[], column_labels }`，可导出的 query_id 与中文表头映射（后端生成 CSV）。
- `insights`（可选）：AI 点评配置 `{ query, description, title?, cache_ttl? }`。
  - `query` 引用 `queries` 里的 query_id，**单独写一条只返回汇总结果的小 SQL**（不要指向明细查询，平台最多只取 50 行发给模型）。
  - `description` 写清每个字段代表什么、口径/公式、重点看什么（如“环比下滑超 10% 算异常”）；模型只看「这条说明 + 汇总数字 + 当前筛选条件」，不看报表 HTML。
  - 配好后门户会在报表右上角自动注入「AI 点评」按钮（点击按当前筛选条件生成文字解读）；页面也可自行调用 `window.vibeInsight(params)` 拿到 `{ text, model }` 自行渲染。免登录分享页不提供点评。

> 布局、组件、主题、栅格一律不再由平台定义 —— 那是你在 HTML 里的自由。

## 页面如何取数（window.vibeQuery 桥接）

平台把当前上线版本的 HTML 放进 `sandbox="allow-scripts allow-popups"` 的 iframe，并向页面注入 `window.vibeQuery`：

```js
// queryId 对应 manifest.queries 的键；params 对应 query.params 声明的变量
const rows = await window.vibeQuery("q_kpi", { month: "2026-10" });
// rows: [{ col: value, ... }, ...]，行级权限已在服务端按当前登录用户裁剪
```

- 页面**只发 `queryId + params`**，绝不拼 SQL、绝不直连数据库、绝不嵌真实数据。
- `vibeQuery` 返回 Promise，失败会 reject（例如越权、超时）。用 `try/catch` 兜底渲染。
- CSV 导出由平台后端生成，页面/门户触发即可（`export.enabled` 时可用）。
- 导出按钮约定：想在某张图表卡片上出现悬停导出按钮，就在该容器上标
  `data-vibe-export="query_id"`（可多个查询各标各的）；门户会给标注的容器注入
  图标按钮，导出时自动带上该查询最近一次取数的 params（即当前筛选状态）。
  未标注的导出查询不会出现按钮。
- 导出参数钩子（可选）：报表定义 `window.__vibeExportParams__(queryId, params)`，
  导出前回调，返回补齐了纯前端筛选状态（如页面过滤的部门）的参数，
  让服务端 SQL 谓词（`{{seg}}` 等）在导出时生效；不定义则用最近取数参数。
- 跳转与弹窗是两回事：报表内部的钻取弹窗、抽屉自己实现即可，平台不参与。
  **跳到平台内另一张报表**用约定标记，由门户接管路由（目标报表的可见性、访问统计按目标报表走）：
  `<a data-vibe-report="report_key">` 或 `window.vibeOpenReport("report_key")`。
  登录态下沿用当前会话直接打开；分享页（免登录）里点击会先要求访客登录，登录后回跳目标报表。
  普通 `<a href="https://...">` 仍是外链：受 `asset_external_allowlist` 约束、在新标签页打开。
  不要把平台内报表写成普通外链，否则会丢掉平台路由、目标报表权限与访问统计。

## 报表开发工作流

两个阶段：**本地狂改（秒级迭代）→ 平台定稿上线（只走一次）**。不要每改一行都过一遍平台。

### 阶段 0 建报表（开发者定）

`create_report(report_key, name)`。`report_key` 全小写字母/数字/下划线，**上线后即成为 URL 一部分，不可改**，必须由开发者命名，AI 不自行起名。

### 阶段 1 定数据契约（开发者确认）

1. `list_connections()` 看可用数据连接（不传用默认连接）；`list_tables(connection?)` 找可查的表，`describe_table("库名.表名" 或 "模式.表名", connection?)` 看字段与注释，`run_query(sql, connection?)` 小样本试跑验口径——**全部从平台走，不要自己拼连接串直连数据库**。
2. 选哪些表、`models` 放什么、`row_filters` 用哪个字段、`export` 开不开放，由开发者拍板；AI 只出方案和风险提示（含暴露了哪一层表、会不会越权或全空）。
3. 写 `asset.json`。

### 阶段 2 准备样例数据

写 `sample_data.json`（`{"queries": {query_id: [行...]}}`），取真实结果前 20~50 行。这是**开发前置**，不是事后附属品——没有样例，页面在无库环境里就没法开发。

### 阶段 3 本地开发与微调（主力阶段）

```bash
pnpm dev:preview        # http://127.0.0.1:5180
```

本地预览器读 `server/data/workspace/<报表id>/{asset.json,index.html,sample_data.json}`，**直接写文件即可**，不需要 `write_file` 上传：

| 模式 | 数据来源 | 用途 | 速度 |
|---|---|---|---|
| 样例数据 | 只读 `sample_data.json` | 调布局、交互、样式 | 毫秒级，不碰平台与 Doris |
| 真实数据 | 转发本地平台 `/api/query` | 验口径、验数字 | 约 1 秒，走网关校验 + 行级权限 + 真实 Doris |

保存文件后 iframe 1 秒内自动重载；页面 JS 报错与 `vibeQuery` 失败会以红色浮层显示在 iframe 底部。

> **验口径用 MCP 的 `run_query`。** 它走数据连接的只读账号、单语句校验与 LIMIT 护栏，和上线后的执行路径一致；不要用本地脚本直连数据库，避免「本地能跑、线上被拒」。

### 阶段 4 定稿存档

`write_file` 上传文件 → `save_version(report_key, note)` 存为版本。平台会校验 manifest + 扫描 HTML；**保存会立即替换当前版本**：已上线的报表直接对业务用户生效（无不可见窗口），新报表仍是下线状态。

### 阶段 5 上线（开发者下达指令）

平台只有「已上线 / 已下线」两种状态，MCP 没有发布工具：由开发者到门户「报表目录」卡片菜单点「上线」才对外生效。**未获开发者明确指令，不得自行上线。** 注意：**对已上线的报表执行 `save_version` 会立即替换线上内容**，保存前必须确认开发者要上线这一版；拿不准就先把报表下线再改。

版本与上下线两条约束（AI 需要知道的平台行为）：

- 留存：每次保存/回滚后，单张报表只保留最近 `VERSION_RETENTION` 个版本快照（默认 5，含当前版本），更早的版本物理删除；回滚目标不在留存内会直接 404。
- 状态：保存与回滚不改上下线状态（指针指向新版本）；已上线报表立即换版、分享链接始终指向线上版本；下线后业务用户与取数网关立即拒绝（开发者仍可见），再上线只切状态、不动版本。

### 远程草稿预览（不装本地预览器时的兜底）

`preview_url(report_key)` 返回 5 分钟短效票据地址，服务端把 `sample_data.json` 注入 `window.__VIBE_SAMPLE__` 并桩化 `vibeQuery`，不需要 Doris、不需要登录态。缺点是票据 5 分钟过期，每轮微调都要重取，只适合临时给别人看一眼。

### 本地仓库模式（历史兼容，新报表走阶段 0-5）

平台已不渲染报表：没有内置布局/组件/主题，`asset.json` 只当数据契约（manifest）。本地开发预览用 `node apps/devpreview/server.mjs`（读 `server/data/workspace/`）或 `preview_url`，新报表一律走阶段 0-5。


1. 建目录 `reports/<报表id>/`：写 `asset.json`（manifest）+ `index.html`（自包含页面）+ `sample_data.json`（可选预览样例）。
2. 对照 `skill/references/dashboard.schema.json` 编写 manifest；SQL 只在业务查询里出现，并带行级占位符。
3. 自检 HTML：无内嵌数据常量、无 SQL 片段、无外部域名引用（这三条正是上传扫描规则）。
4. 上传保存为版本：`PUT /api/dashboards/<报表id>/asset`（body `{ manifest, html, note? }`）——平台校验 manifest + 扫描 HTML，通过后追加快照并立即替换当前版本（已上线直接生效）。
5. 上线：由开发者在门户点「上线」；平台没有单独的发布接口。

## 常用命令

```bash
# 刷新 manifest JSON Schema
cd server && .venv/Scripts/python scripts/export_schema.py

# 后端测试
cd server && .venv/Scripts/python -m pytest -q

# 前端构建
pnpm -r build
```

> 安全边界（CSP 头 / 独立子域沙箱 / 一次性 token / 双仓拆分）属下一专项，当前以「静态扫描 + 服务端行级权限」保证端侧只定义、平台执行。

## 风格 skill（社区可扩展）

平台不校验报表视觉风格。报表工程师可自建「风格 skill」沉淀配色/图表/排版偏好，参考 `skill/examples/`。平台只对数据契约与 HTML 安全红线负责。
