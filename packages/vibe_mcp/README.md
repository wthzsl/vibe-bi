# vibe-mcp：AI 编辑器开发看板（远程 MCP）

让报表工程师**全部在云平台上开发看板**：本地不需要连 Doris、不存放报表文件，所有文件由平台托管，表结构与表级权限由 Doris 只读账号实时提供。

MCP 工具已经内置在平台里，端点固定为 `/mcp`（Streamable HTTP）。

## 客户端配置（推荐）

在 Qoder / Claude 的 MCP 服务器配置里加一项，只需地址 + 令牌请求头，**不用安装 Python 或插件**：

```json
{
  "type": "http",
  "url": "http://<平台地址>/mcp",
  "headers": { "Authorization": "Bearer vbt_xxxxxxxx" }
}
```

- 平台地址：生产环境就是门户地址，例如 `http://平台地址:8080`；
- 令牌：门户「访问令牌」页生成（`vbt_` 开头），权限随账号角色（查看 / 开发 / 管理），撤销后立即失效。生成成功时会直接给出可复制的完整配置。

令牌走请求头逐请求透传，平台的审计与权限完全按持有人账号执行。

## 工具清单

| 工具 | 说明 |
| --- | --- |
| `list_reports` | 列出当前用户可开发的看板 |
| `create_report(report_key, name)` | 新建看板 |
| `list_files(report_key)` | 列出云端文件 |
| `read_file(report_key, name)` | 读文件（asset.json / index.html / sample_data.json） |
| `write_file(report_key, name, content)` | 写文件（覆盖，记审计） |
| `list_tables(database?, keyword?)` | 列出 Doris 可访问的表与表注释 |
| `describe_table(table)` | 查看字段（名称/类型/可空/注释），table 写 `库名.表名` |
| `run_query(sql, limit?)` | 试跑只读 SQL（单条、禁 DML/DDL、强制 LIMIT） |
| `save_version(report_key, note?)` | 工作区文件上传保存为新版本（平台校验 + 扫描） |
| `publish(report_key, version_id?)` | 发布（默认最新版本） |
| `preview_url(report_key)` | 草稿预览地址（注入样例数据，浏览器直接打开） |

## 开发流程

1. `create_report` 建看板，`list_tables` / `describe_table` / `run_query` 摸清真实表结构与口径；
2. `write_file` 产出 `asset.json`（取数契约）+ `index.html`（页面）+ `sample_data.json`（样例）；
3. `preview_url` 打开预览看效果，改到满意；
4. `save_version` 存版本，`publish` 发布，业务用户在门户即可访问。

## 本机 stdio 模式（可选，仅调试用）

远程接入不可用时，也可以在本机直接跑这个包，工具实现与远程完全一致：

```bash
pip install -e packages/vibe_mcp
```

MCP 服务器类型选 `stdio`，命令填 `vibe-mcp`（或 `packages/vibe_mcp` 所在 venv 里的可执行文件），并配置：

- `VIBE_API_URL`：平台地址，如 `http://127.0.0.1:8000`
- `VIBE_TOKEN`：门户生成的个人令牌（`vbt_` 开头）
