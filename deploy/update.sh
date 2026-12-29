#!/usr/bin/env bash
# 测试服务器一键更新：拉代码 → 装依赖 → 构建前端 → 数据库迁移 → 重启 → 自检
#
# 用法（服务器上，部署账号，不需要 sudo 前缀）：
#   bash /opt/vibe-bi/deploy/update.sh          # 日常更新（只允许快进；仅后端改动时跳过前端构建）
#   bash /opt/vibe-bi/deploy/update.sh --reset  # 历史被重写/分叉时强制对齐远程
#   bash /opt/vibe-bi/deploy/update.sh --rebuild # 强制重新构建前端
#   bash /opt/vibe-bi/deploy/update.sh --build-only # 只构建前端并原子替换 dist，不装依赖、不迁移、不重启
#
# 说明：
#   - .env / vibe_bi.db / venv / 前端 dist 都不在 git 里，更新不会碰它们
#   - 服务器上受版本控制的文件有本地改动时会中止，防止误覆盖
#   - 前端 dist 不在仓库里：apps/、packages/ 或依赖声明有变化时才重建，其余情况跳过
#   - --build-only 用于纯前端改动：服务保持运行，新首页由现有进程直接提供；如有后端改动会告警但不会生效
set -euo pipefail

APP_DIR=${APP_DIR:-/opt/vibe-bi}
REMOTE=gitlab
BRANCH=main
SERVICE=vibe-bi

RESET=0
REBUILD=0
BUILD_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --reset) RESET=1 ;;
    --rebuild) REBUILD=1 ;;
    --build-only) BUILD_ONLY=1 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "未知参数: $arg（支持 --reset / --rebuild / --build-only）" >&2; exit 2 ;;
  esac
done

step() { echo; echo "==> $*"; }
fail() { echo "!! $*" >&2; exit 1; }

# ---------- 阶段一：更新代码 ----------
# 代码更新后本脚本自身可能变化，重新执行一次，用新版本跑后面的步骤
if [ -z "${VIBE_BI_POST_GIT:-}" ]; then
  cd "$APP_DIR"
  command -v git >/dev/null || fail "找不到 git"
  # 未配置凭据时直接报错，不要挂在交互式密码提示上
  export GIT_TERMINAL_PROMPT=0

  PREV_SHA=$(git rev-parse HEAD)
  echo "==> 当前版本：$(git log --oneline -1)"

  if [ -n "$(git status --porcelain -uno)" ]; then
    git status --short -uno >&2
    fail "服务器上受版本控制的文件有本地改动，已中止（确认可丢弃后改用 --reset）"
  fi

  git fetch "$REMOTE" "$BRANCH" \
    || fail "拉取失败。若是认证问题，先在服务器配置免密拉取（见 doc/deploy-test-server.md）"
  if [ "$RESET" = 1 ]; then
    echo "==> 强制对齐 $REMOTE/$BRANCH（--reset）"
    git reset --hard "$REMOTE/$BRANCH"
  else
    git merge --ff-only "$REMOTE/$BRANCH" \
      || fail "无法快进合并（历史分叉）。确认无本地改动后改用 --reset"
  fi
  echo "==> 已更新：$(git log --oneline -1)"

  export VIBE_BI_POST_GIT=1
  export VIBE_BI_PREV_SHA="$PREV_SHA"
  args=()
  if [ "$RESET" = 1 ]; then args+=(--reset); fi
  if [ "$REBUILD" = 1 ]; then args+=(--rebuild); fi
  if [ "$BUILD_ONLY" = 1 ]; then args+=(--build-only); fi
  exec bash "$0" ${args[@]+"${args[@]}"}
fi

cd "$APP_DIR"

# 读 server/.env 的单键值；变量缺失时 grep 退出码为 1，这里吞掉
env_get() { grep -E "^$1=" server/.env 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' || true; }

# 子路径部署（如 /vibe-bi/）时前端构建需要 base 前缀，值放 server/.env，不进仓库
VITE_BASE_PATH=$(env_get VITE_BASE_PATH)
export VITE_BASE_PATH

# ---------- 阶段二：装依赖、构建、迁移、重启 ----------
# 前端只有相关文件变了才重建；dist 不随仓库分发，首次或缺失时必须构建
NEED_FRONTEND=0
FRONTEND_REASON="仅后端改动，跳过前端依赖安装与构建"
if [ "$BUILD_ONLY" = 1 ]; then
  NEED_FRONTEND=1
  FRONTEND_REASON="--build-only 仅构建前端"
elif [ "$REBUILD" = 1 ]; then
  NEED_FRONTEND=1
  FRONTEND_REASON="--rebuild 强制重建"
elif [ ! -f apps/portal/dist/index.html ]; then
  NEED_FRONTEND=1
  FRONTEND_REASON="dist 不存在"
elif [ -n "${VIBE_BI_PREV_SHA:-}" ] \
     && ! git diff --quiet "$VIBE_BI_PREV_SHA" HEAD -- \
          apps/portal packages pnpm-lock.yaml package.json pnpm-workspace.yaml; then
  NEED_FRONTEND=1
  FRONTEND_REASON="前端相关文件有改动"
fi

if [ "$BUILD_ONLY" = 1 ] && [ -n "${VIBE_BI_PREV_SHA:-}" ] \
   && ! git diff --quiet "$VIBE_BI_PREV_SHA" HEAD -- server packages/vibe_mcp; then
  echo "[WARN] 本次区间包含后端改动（server/ 或 packages/vibe_mcp）；--build-only 不装依赖、不迁移、不重启，后端仍运行旧代码，需完整更新才生效" >&2
fi

# 端口以 server/.env 为准：PORT 主端口；HTTPS_PORT 为空时 PORT 的协议由 TLS_CERT 决定
PORT=$(env_get PORT); PORT=${PORT:-8080}
HTTPS_PORT=$(env_get HTTPS_PORT)
TLS_CERT=$(env_get TLS_CERT)

# 本机自检用 127.0.0.1 与证书域名不一致，不校验证书链
check_health() {
  local scheme=$1 port=$2 out=""
  local -a extra=()
  [ "$scheme" = https ] && extra=(-k)
  for _ in $(seq 1 20); do
    out=$(curl "${extra[@]}" -fsS "${scheme}://127.0.0.1:${port}/api/health" 2>/dev/null || true)
    [ -n "$out" ] && break
    sleep 1
  done
  echo "$out"
}

if [ "$NEED_FRONTEND" = 1 ]; then
  if ! command -v pnpm >/dev/null 2>&1 && [ -s "$HOME/.nvm/nvm.sh" ]; then
    # nvm 只在交互式 shell 里自动加载，兜底一次
    . "$HOME/.nvm/nvm.sh"
    nvm use --silent default >/dev/null 2>&1 || true
  fi
  command -v pnpm >/dev/null || fail "找不到 pnpm（先确认 Node/pnpm 已安装，例如 nvm 的 Node 22）"

  step "1/5 安装 Node 依赖（$FRONTEND_REASON）"
  pnpm install --frozen-lockfile

  step "2/5 构建前端"
  if [ "$BUILD_ONLY" = 1 ]; then
    # 先构建到临时目录再整体替换，构建期间旧产物照常提供服务
    rm -rf apps/portal/dist.next
    PORTAL_DIST_DIR=dist.next pnpm --filter @vibe/portal build
    [ -f apps/portal/dist.next/index.html ] || fail "构建产物缺失：apps/portal/dist.next/index.html"
    rm -rf apps/portal/dist.prev
    if [ -d apps/portal/dist ]; then mv apps/portal/dist apps/portal/dist.prev; fi
    if ! mv apps/portal/dist.next apps/portal/dist; then
      [ -d apps/portal/dist.prev ] && mv apps/portal/dist.prev apps/portal/dist
      fail "替换前端产物失败，已恢复旧版本"
    fi
    rm -rf apps/portal/dist.prev
  else
    pnpm --filter @vibe/portal build
    [ -f apps/portal/dist/index.html ] || fail "构建产物缺失：apps/portal/dist/index.html"
  fi
else
  step "1/5 安装 Node 依赖（跳过：$FRONTEND_REASON）"
  step "2/5 构建前端（跳过：$FRONTEND_REASON）"
fi

if [ "$BUILD_ONLY" = 1 ]; then
  step "3/5 安装 Python 依赖（跳过：--build-only）"
  step "4/5 数据库迁移（跳过：--build-only）"
  step "5/5 重启服务（跳过：--build-only，前端产物已原子替换）"

  if [ -n "$HTTPS_PORT" ]; then
    HEALTH=$(check_health http "$PORT")
    [ -n "$HEALTH" ] || fail "服务健康检查失败（HTTP ${PORT}）：--build-only 未重启服务，请查看 journalctl -u $SERVICE"
    BASE_URL="http://127.0.0.1:${PORT}"
  else
    SCHEME=http
    [ -n "$TLS_CERT" ] && SCHEME=https
    HEALTH=$(check_health "$SCHEME" "$PORT")
    [ -n "$HEALTH" ] || fail "服务健康检查失败（${SCHEME} ${PORT}）：--build-only 未重启服务，请查看 journalctl -u $SERVICE"
    BASE_URL="${SCHEME}://127.0.0.1:${PORT}"
  fi

  # 确认现有进程已经在返回新首页（未重启也能生效）
  ASSET=$(grep -oE 'assets/[^"]+\.js' apps/portal/dist/index.html | head -1 || true)
  BASE_PREFIX=${VITE_BASE_PATH:-/}
  case "$BASE_PREFIX" in */) ;; *) BASE_PREFIX="$BASE_PREFIX/" ;; esac
  CURL_EXTRA=()
  [ "${BASE_URL%%:*}" = https ] && CURL_EXTRA=(-k)
  HOME_HTML=$(curl "${CURL_EXTRA[@]}" -fsS "${BASE_URL}${BASE_PREFIX}" 2>/dev/null || true)
  if [ -z "$ASSET" ] || ! printf '%s' "$HOME_HTML" | grep -qF "$ASSET"; then
    fail "新首页未生效：现有进程未返回新产物 ${ASSET}（服务未重启，请排查 PORTAL_DIST 配置）"
  fi

  echo
  echo "===== 仅前端构建完成（服务未重启）====="
  echo "版本    ：$(git log --oneline -1)"
  echo "服务状态：$(systemctl is-active "$SERVICE")"
  echo "健康检查：$HEALTH"
  echo "首页校验：已提供 ${ASSET}"
  exit 0
fi

# 每次部署都安装：幂等且能修复上次安装失败留下的缺包
step "3/5 安装 Python 依赖"
venv/bin/pip install -i "${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}" ./packages/vibe_mcp ./server

step "4/5 数据库迁移"
( cd server && ../venv/bin/alembic upgrade head )

step "5/5 重启服务并自检"
sudo systemctl restart "$SERVICE"

if [ -n "$HTTPS_PORT" ]; then
  HEALTH=$(check_health http "$PORT")
  [ -n "$HEALTH" ] || { sudo journalctl -u "$SERVICE" -n 30 --no-pager; fail "健康检查失败（HTTP ${PORT}），见上方服务日志"; }
  TLS_HEALTH=$(check_health https "$HTTPS_PORT")
  [ -n "$TLS_HEALTH" ] || { sudo journalctl -u "$SERVICE" -n 30 --no-pager; fail "健康检查失败（HTTPS ${HTTPS_PORT}），见上方服务日志"; }
else
  SCHEME=http
  [ -n "$TLS_CERT" ] && SCHEME=https
  HEALTH=$(check_health "$SCHEME" "$PORT")
  [ -n "$HEALTH" ] || { sudo journalctl -u "$SERVICE" -n 30 --no-pager; fail "健康检查失败（${SCHEME} ${PORT}），见上方服务日志"; }
fi

echo
echo "===== 更新完成 ====="
echo "版本    ：$(git log --oneline -1)"
echo "服务状态：$(systemctl is-active "$SERVICE")"
echo "健康检查：$HEALTH"
HOSTNAME_FQDN=$(hostname -f 2>/dev/null || hostname)
PUBLIC_URL=$(env_get PUBLIC_URL)
if [ -n "$HTTPS_PORT" ]; then
  echo "门户    ：http://${HOSTNAME_FQDN}:${PORT}"
  echo "分享页  ：https://${HOSTNAME_FQDN}:${HTTPS_PORT}"
elif [ -n "$PUBLIC_URL" ]; then
  echo "对内    ：${SCHEME}://127.0.0.1:${PORT}"
  echo "对外    ：${PUBLIC_URL}"
elif [ "$SCHEME" = https ]; then
  echo "门户    ：https://${HOSTNAME_FQDN}:${PORT}"
else
  echo "门户    ：http://${HOSTNAME_FQDN}:${PORT}"
fi
