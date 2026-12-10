#!/usr/bin/env bash
# 测试服务器一键更新：拉代码 → 装依赖 → 构建前端 → 数据库迁移 → 重启 → 自检
#
# 用法（服务器上，部署账号，不需要 sudo 前缀）：
#   bash /opt/vibe-bi/deploy/update.sh          # 日常更新（只允许快进；仅后端改动时跳过前端构建）
#   bash /opt/vibe-bi/deploy/update.sh --reset  # 历史被重写/分叉时强制对齐远程
#   bash /opt/vibe-bi/deploy/update.sh --rebuild # 强制重新构建前端
#
# 说明：
#   - .env / vibe_bi.db / venv / 前端 dist 都不在 git 里，更新不会碰它们
#   - 服务器上受版本控制的文件有本地改动时会中止，防止误覆盖
#   - 前端 dist 不在仓库里：apps/、packages/ 或依赖声明有变化时才重建，其余情况跳过
set -euo pipefail

APP_DIR=${APP_DIR:-/opt/vibe-bi}
REMOTE=gitlab
BRANCH=main
PORT=8080
SERVICE=vibe-bi

RESET=0
REBUILD=0
for arg in "$@"; do
  case "$arg" in
    --reset) RESET=1 ;;
    --rebuild) REBUILD=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "未知参数: $arg（支持 --reset / --rebuild）" >&2; exit 2 ;;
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
  exec bash "$0" ${args[@]+"${args[@]}"}
fi

cd "$APP_DIR"

# ---------- 阶段二：装依赖、构建、迁移、重启 ----------
# 前端只有相关文件变了才重建；dist 不随仓库分发，首次或缺失时必须构建
NEED_FRONTEND=0
FRONTEND_REASON="仅后端改动，跳过前端依赖安装与构建"
if [ "$REBUILD" = 1 ]; then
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
  pnpm --filter @vibe/portal build
  [ -f apps/portal/dist/index.html ] || fail "构建产物缺失：apps/portal/dist/index.html"
else
  step "1/5 安装 Node 依赖（跳过：$FRONTEND_REASON）"
  step "2/5 构建前端（跳过：$FRONTEND_REASON）"
fi

if [ -n "${VIBE_BI_PREV_SHA:-}" ] \
   && ! git diff --quiet "$VIBE_BI_PREV_SHA" HEAD -- \
        server/pyproject.toml packages/vibe_mcp; then
  step "3/5 安装 Python 依赖（server/pyproject.toml 或 MCP 包有变化）"
  venv/bin/pip install ./packages/vibe_mcp ./server
else
  step "3/5 安装 Python 依赖（依赖声明未变，跳过）"
fi

step "4/5 数据库迁移"
( cd server && ../venv/bin/alembic upgrade head )

step "5/5 重启服务并自检"
sudo systemctl restart "$SERVICE"

# 配置了 TLS 时自检走 https；127.0.0.1 与证书域名不一致，本机自检不校验证书链
SCHEME=http
CURL_TLS=()
if grep -q '^TLS_CERT=' server/.env 2>/dev/null; then
  SCHEME=https
  CURL_TLS=(-k)
fi

HEALTH=""
for _ in $(seq 1 20); do
  HEALTH=$(curl "${CURL_TLS[@]}" -fsS "${SCHEME}://127.0.0.1:${PORT}/api/health" 2>/dev/null || true)
  [ -n "$HEALTH" ] && break
  sleep 1
done
[ -n "$HEALTH" ] || { sudo journalctl -u "$SERVICE" -n 30 --no-pager; fail "健康检查失败，见上方服务日志"; }

echo
echo "===== 更新完成 ====="
echo "版本    ：$(git log --oneline -1)"
echo "服务状态：$(systemctl is-active "$SERVICE")"
echo "健康检查：$HEALTH"
echo "页面    ：${SCHEME}://$(hostname -f 2>/dev/null || hostname):${PORT}"
