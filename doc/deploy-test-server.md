# 内测部署手册（单进程同源，Ubuntu 24.04）

适用：一台 Linux 服务器（示例 4C16G，可与 DataX 共用），无 Docker、无 nginx。
形态：nginx 监听 443 终止 TLS 并反代到 `127.0.0.1:8081`；一个 Python 进程（systemd 守护）只在内网回环提供前端页面与 API，不直接对外。

## 0. 前置条件

- Ubuntu 22.04/24.04，Python 3.11+
- 已安装 `python3-venv`（Ubuntu 默认不带：`sudo apt install -y python3.12-venv`）
- 服务器可访问 Doris FE 的 9030 端口
- 办公网可访问服务器 443 端口（nginx 唯一对外入口；应用端口不对内网开放）
- 部署账号有 sudo

## 1. 本机构建并打包（项目根目录）

```bash
pnpm install
pnpm --filter @vibe/portal build

tar czf vibe-bi-deploy.tgz \
  --exclude='server/.venv' \
  --exclude='server/venv' \
  --exclude='server/vibe_bi.db*' \
  --exclude='server/data' \
  --exclude='server/.env' \
  --exclude='*.egg-info' \
  --exclude='.pytest_cache' \
  --exclude='.ruff_cache' \
  --exclude='*.log' \
  --exclude='__pycache__' \
  server reports apps/portal/dist deploy
```

> 构建产物默认走同源相对路径（`/api/...`），无需设置 `VITE_API_BASE`。

## 2. 上传

```bash
scp vibe-bi-deploy.tgz <部署账号>@<服务器IP>:/tmp/
```

## 3. 解压与安装依赖

```bash
sudo mkdir -p /opt/vibe-bi
sudo chown "$(id -un):$(id -gn)" /opt/vibe-bi
tar xzf /tmp/vibe-bi-deploy.tgz -C /opt/vibe-bi
cd /opt/vibe-bi

python3 -m venv venv
./venv/bin/pip install -U pip
./venv/bin/pip install ./packages/vibe_mcp ./server
```

pip 超时/无外网时改用镜像，例如：

```bash
./venv/bin/pip install ./packages/vibe_mcp ./server -i https://pypi.tuna.tsinghua.edu.cn/simple
```

## 4. 配置 server/.env

```bash
cd /opt/vibe-bi/server
cp .env.example .env
openssl rand -hex 32   # 输出粘贴到 JWT_SECRET
chmod 600 .env
vi .env
```

必改项：

```ini
DATABASE_URL=sqlite+aiosqlite:///./vibe_bi.db
JWT_SECRET=<上一步生成的 64 位十六进制>
DORIS_HOSTS=<FE节点1>,<FE节点2>,<FE节点3>
DORIS_PORT=9030
DORIS_USER=readonly
DORIS_PASSWORD=<只读账号密码>
REPORTS_ROOT=../reports
WHITELIST_PATH=../reports/metadata/whitelist.json
MODELS_PATH=../reports/metadata/models.json
SEED_DEV_ADMIN=true
DEV_ADMIN_PASSWORD=<管理员初始密码，至少 8 位>
```

说明：
- `DORIS_HOSTS` 逗号分隔，代码取第一个节点连接。
- `DBT_PROJECT_PATH` 不参与启动，内测阶段可留空；需要刷新 dbt 元数据时再指向真实项目。
- `SEED_DEV_ADMIN=true` 时：`DEV_ADMIN_USERNAME`（默认 `dev-admin`）自动获得 admin 角色；关闭后启动不再补建该账号。`DEV_ADMIN_PASSWORD` 只在首次启动、该账号尚无密码时写入；登录平台后可在「平台管理」给同事建号并重置密码。
- 正式推广前必须接企微 OAuth 或保留密码体系，并关闭 `SEED_DEV_ADMIN`（否则删掉的开发管理员会被重建）。

## 5. 初始化数据库

```bash
cd /opt/vibe-bi/server
../venv/bin/alembic upgrade head
```

## 6. 安装并启动服务

```bash
sudo sed -i "s/__DEPLOY_USER__/$(id -un)/g" /opt/vibe-bi/deploy/vibe-bi.service
sudo cp /opt/vibe-bi/deploy/vibe-bi.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now vibe-bi
systemctl status vibe-bi --no-pager
```

## 6.1 安装 nginx（TLS 终止 + 反代）

```bash
sudo apt install -y nginx
sudo install -d -m 755 /opt/vibe-bi/certs      # 证书与私钥放这里（key 权限 600）
sudo cp /opt/vibe-bi/deploy/nginx-vibe-bi.conf /etc/nginx/conf.d/vibe-bi.conf
# 按实际域名/证书文件名调整 conf 后再校验
sudo nginx -t && sudo systemctl enable --now nginx && sudo systemctl reload nginx
```

`.env` 中应用改为只监听回环：`HOST=127.0.0.1`、`PORT=8081`，不要配 `TLS_CERT`/`TLS_KEY`（TLS 已由 nginx 终止）。

## 7. 验证

```bash
curl -s http://127.0.0.1:8081/api/health
# 期望：{"status":"ok","app":"vibe-bi"}
curl -sk https://127.0.0.1/api/health
# 期望同上：nginx 443 → 应用 8081 链路通
```

浏览器打开 `https://<域名>`：

1. 用 `DEV_ADMIN_USERNAME` 与 `DEV_ADMIN_PASSWORD` 登录（自动 admin）
2. 打开一张示例报表，确认能查出数据
3. 「平台管理 → 新建用户」给试点同事建号并分配 `developer` / `viewer` 角色

## 8. 日常运维

```bash
journalctl -u vibe-bi -f          # 实时日志
sudo systemctl restart vibe-bi    # 重启
sudo systemctl stop vibe-bi       # 停止
```

更新版本（推荐）：在服务器上执行 `bash /opt/vibe-bi/deploy/update.sh`，一条命令完成拉代码 → 装依赖 → 构建前端 → 数据库迁移 → 重启 → 健康检查。

- 日常更新只允许快进；历史被重写导致分叉时用 `--reset`（会丢弃服务器上受版本控制的本地改动，执行前先 `git status --short` 确认）。
- 仅后端改动时自动跳过前端依赖安装与构建（判断依据：`apps/`、`packages/`、`pnpm-lock.yaml`、`package.json`、`pnpm-workspace.yaml`）；需要强制重建用 `--rebuild`。
- `.env`、`vibe_bi.db`、`venv`、`apps/portal/dist` 都不在 git 里，更新不会覆盖它们。
- 前端 `dist` 不随仓库分发，脚本每次都会重新构建；手工更新时最容易漏掉这一步。
- 首次使用（服务器还没有这个脚本时）先拉一次：
  `cd /opt/vibe-bi && git pull gitlab main && bash deploy/update.sh`
- 脚本末尾会打印版本、服务状态和健康检查结果；三项都正常才算更新完成。

手工更新（脚本不可用时）：`git pull` → `pnpm install --frozen-lockfile` → `pnpm --filter @vibe/portal build` → `cd server && ../venv/bin/alembic upgrade head` → `sudo systemctl restart vibe-bi` → `curl -s http://127.0.0.1:8080/api/health`。

### 免密拉取（一次性配置）

GitLab 支持只读令牌：右上角头像 → Preferences → Access Tokens，新建令牌，勾 `read_repository` 即可（可吊销、不影响登录，比用账号密码安全）。然后在服务器上：

```bash
cd /opt/vibe-bi
git config credential.helper store    # 只对当前仓库生效
git fetch gitlab                      # 用户名填 GitLab 账号，密码填令牌
chmod 600 ~/.git-credentials
```

之后 `git fetch` / 更新脚本不再询问。凭据以明文存在 `~/.git-credentials`（600 权限），介意的话改用 `cache` 模式（只存内存，重启失效）：`git config credential.helper 'cache --timeout=86400'`。

验证：`GIT_TERMINAL_PROMPT=0 git fetch gitlab` 无任何提示直接返回即成功。

## 排错

| 现象 | 处理 |
|---|---|
| `curl` 连接被拒 | `journalctl -u vibe-bi -n 50` 看启动报错 |
| 页面白屏/404 | 确认 `apps/portal/dist/index.html` 已打包上传 |
| 登录成功但接口 404 | 确认构建产物里不含 `127.0.0.1:8000` |
| 查询报错 | 服务器上测 Doris 9030 连通性，核对 `.env` 密码 |
| 8080 被占用 | service 里加 `Environment=PORT=8081` 后重启 |
| pip 安装超时 | 使用内网/清华 PyPI 镜像 |

## 安全边界（内测阶段）

- 仅内网访问，不要映射公网
- Mock 登录：任何人输入任意用户名都能进入并自动建档，`dev-admin` 是管理员
- 正式推广前必须完成：企微 OAuth 替换登录、`SEED_DEV_ADMIN=false`、`JWT_SECRET` 轮换
