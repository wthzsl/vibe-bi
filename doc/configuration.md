# 配置说明

平台配置统一走环境变量。开发与单机部署从模板复制一份：

```bash
cd server
cp .env.example .env
chmod 600 .env        # 内含密钥，限制读写权限
```

`.env` 放在 `server/` 目录，服务从该目录启动时自动加载。变量名大小写不敏感。生产环境建议由 systemd `EnvironmentFile` 或容器环境变量注入，不落盘到代码目录以外的地方。

## 必填项

| 变量 | 说明 |
|---|---|
| `DORIS_HOSTS` | Doris FE 地址，逗号分隔；网关取第一个节点连接 |
| `DORIS_PASSWORD` | 只读账号密码（禁止使用 root） |
| `JWT_SECRET` | 会话签名密钥，生产用 `openssl rand -hex 32` 生成 64 位十六进制 |

## 基础

| 变量 | 默认 | 说明 |
|---|---|---|
| `APP_NAME` | `vibe-bi` | 服务名，出现在健康检查与 OpenAPI 中 |
| `SEED_DEV_ADMIN` | `false` | 启动时自动创建/提权开发管理员。仅本地开发显式开启；生产保持 `false`，否则已删除的账号会被重新建回来 |
| `DEV_ADMIN_USERNAME` | `dev-admin` | 开发便利账号，仅 `SEED_DEV_ADMIN=true` 生效 |
| `DEV_ADMIN_PASSWORD` | 空 | 开发管理员初始密码。仅在该账号尚无密码时写入，重启不会覆盖已改密码；为空则该账号无法登录 |

> 账号由管理员在「平台管理 → 新建用户」创建，不存在自注册。生产环境必须保持 `SEED_DEV_ADMIN=false`；届时先通过正式登录链路建档再分配角色。

## 监听与 HTTPS

| 变量 | 默认 | 说明 |
|---|---|---|
| `PORT` | `8080` | 主端口；未设 `HTTPS_PORT` 时由是否配置证书决定走 HTTP 还是 HTTPS（如 `PORT=443` 即全站加密） |
| `HTTPS_PORT` | 空 | 双端口模式：`PORT` 明文 + 本端口加密（如 `80`/`443`）；须同时配置 `TLS_CERT` 与 `TLS_KEY` |
| `TLS_CERT` | 空 | PEM 证书链路径（含中间证书） |
| `TLS_KEY` | 空 | PEM 私钥路径，权限建议 `600` |
| `SHARE_BASE_URL` | 空 | 分享链接对外基地址；仅在门户与分享页不同协议/端口时需要，否则跟随当前访问来源 |

> 生产推荐 nginx 终止 TLS 后反代到 `127.0.0.1` 上的应用（示例配置见 `deploy/nginx-vibe-bi.conf`），应用本身不绑特权端口、不直接对外。

## 元数据库

| 变量 | 默认 | 说明 |
|---|---|---|
| `DATABASE_URL` | `sqlite+aiosqlite:///./vibe_bi.db` | 建议生产切 MySQL 8.0.13+ |

切换 MySQL：

```ini
DATABASE_URL=mysql+aiomysql://user:password@host:3306/vibe_bi
```

```bash
pip install pymysql   # Alembic 迁移走同步驱动
alembic upgrade head
```

迁移前先在测试库完整跑一遍。SQLite 单文件适合内测与单机部署。

## Doris 数据源

| 变量 | 默认 | 说明 |
|---|---|---|
| `DORIS_HOSTS` | `127.0.0.1` | FE 地址，逗号分隔 |
| `DORIS_PORT` | `9030` | MySQL 协议端口 |
| `DORIS_USER` | `readonly` | 只读账号 |
| `DORIS_PASSWORD` | 空 | 只读账号密码 |
| `DORIS_DATABASE` | `ods` | 默认库 |

## 查询与导出护栏

| 变量 | 默认 | 说明 |
|---|---|---|
| `QUERY_LIMIT` | `5000` | 单次交互查询最大行数 |
| `QUERY_TIMEOUT_SECONDS` | `30` | 查询超时 |
| `QUERY_MAX_CONCURRENCY` | `50` | 查询并发上限 |
| `CACHE_TTL_SECONDS` | `60` | 查询结果缓存时长 |
| `EXPORT_LIMIT` | `100000` | 单次导出最大行数 |
| `EXPORT_BATCH_SIZE` | `2000` | 导出分批读取的批大小 |
| `EXPORT_TIMEOUT_SECONDS` | `300` | 导出超时 |

## 资源目录

| 变量 | 默认 | 说明 |
|---|---|---|
| `REPORTS_ROOT` | `../reports` | 报表资产目录（相对 server/） |
| `WORKSPACE_ROOT` | `./data/workspace` | 云端工作区文件目录 |
| `DASHBOARD_FILE_FALLBACK` | `true` | 库中找不到已发布配置时，是否回退读 reports/<id>/dashboard.json（仅开发/预览建议开启） |
| `VERSION_RETENTION` | `5` | 单张报表保留的版本数（含线上版本），`<=0` 不裁剪 |

表结构与表级权限不再落本地快照：开发通道（`/api/dev/tables`、`describe_table`、`run_query`）实时读 Doris，权限由只读账号决定。

## 浏览器与资产安全

| 变量 | 默认 | 说明 |
|---|---|---|
| `CORS_ORIGINS` | 本地 5173 / 5174 | 逗号分隔的跨域白名单；同源部署可留空 |
| `ASSET_EXTERNAL_ALLOWLIST` | 空 | 报表 HTML 允许引用的外部域名（CDN 资源、`href` 跳转链接同规则）；**留空表示拒绝一切外部域名**。报表页 iframe 已放行 `allow-popups`，白名单内链接点击后在新标签页打开。跳到平台内报表不走外链：用 `data-vibe-report="report_key"` 标记，由门户路由打开，不参与域名白名单 |

## MCP 远程接入

AI 编辑器（Qoder / Claude 等）连平台内置的 MCP 端点 `POST /mcp`，令牌走请求头 `Authorization: Bearer vbt_...`，一个部署服务所有终端。

| 变量 | 默认 | 说明 |
|---|---|---|
| `MCP_ALLOWED_HOSTS` | 空 | `/mcp` 的 Host 白名单（逗号分隔，如 `平台地址:8080`）。空 = 关闭 DNS 重绑定校验，适合办公网直连；挂公网域名时建议显式填写 |

## 安全清单

- `JWT_SECRET` 用 `openssl rand -hex 32` 生成，定期轮换（轮换会让所有已登录用户失效）。
- `.env` 权限 600，绝不入库；仓库只保留 `.env.example`。
- Doris 网关只用只读账号；dbt 等写操作使用独立账号。
- 正式推广前：接入企业 OAuth 或保留账号密码体系并保持 `SEED_DEV_ADMIN=false`、`CORS_ORIGINS` 收敛到正式域名。
