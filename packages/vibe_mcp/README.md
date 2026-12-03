# vibe-mcp：Qoder 云端看板开发插件

让报表工程师**全部在云平台上开发看板**：本地不需要连 Doris、不需要连 dbt、不存放报表文件，所有文件与元数据由平台托管。

## 工具清单

| 工具 | 说明 |
| --- | --- |
| `list_reports` | 列出当前用户可开发的看板 |
| `create_report(report_key, name)` | 新建看板 |
| `list_files(report_key)` | 列出云端文件 |
| `read_file(report_key, name)` | 读文件（asset.json / index.html / sample_data.json） |
| `write_file(report_key, name, content)` | 写文件（覆盖，记审计） |
| `get_whitelist()` | 模型白名单（可取的数表） |
| `get_models()` | 表结构清单（模型 / 字段 / 口径） |
| `save_version(report_key, note?)` | 工作区文件上传保存为新版本（平台校验 + 扫描） |
| `publish(report_key, version_id?)` | 发布（默认最新版本） |
| `preview_url(report_key)` | 草稿预览地址（注入样例数据，浏览器直接打开） |

## 在 Qoder 里配置

新增 MCP 服务器，类型 `stdio`，配置两个环境变量：

- `VIBE_API_URL`：平台地址，如 `http://127.0.0.1:8000`（生产填正式域名）
- `VIBE_TOKEN`：平台登录 token（portal 登录后签发；开发期可用 mock 登录 `POST /api/auth/login` 获取）

启动命令（示例，按本机路径调整）：

```
D:\myproject\vibe-bi\server\.venv\Scripts\vibe-mcp.exe
```

## 开发流程

1. `create_report` 建看板，`get_models` / `get_whitelist` 取元数据；
2. `write_file` 产出 `asset.json`（取数契约）+ `index.html`（页面）+ `sample_data.json`（样例）；
3. `preview_url` 打开预览看效果，改到满意；
4. `save_version` 存版本，`publish` 发布，业务用户在门户即可访问。
