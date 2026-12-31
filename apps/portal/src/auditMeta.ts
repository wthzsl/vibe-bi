/**
 * 审计动作元数据：中文动作名、风险级别、开发调试判断、详情摘要与格式化。
 * raw action 仅作技术标识（副标题 / Tooltip），主文案一律用中文。
 */

export type AuditRisk = "danger" | "warning" | null;

export interface ActionMeta {
  label: string;
  risk: AuditRisk;
}

export const AUDIT_CATEGORY_LABELS: Record<string, string> = {
  report: "报表",
  account: "账号与部门",
  login: "登录",
  token: "令牌",
  dev: "开发工具",
  other: "其他",
};

const PROVIDER_LABELS: Record<string, string> = { wecom: "企业微信" };

const STATUS_LABELS: Record<string, string> = {
  active: "已上线",
  offline: "已下线",
  archived: "已删除",
};

const VISIBILITY_SCOPE_LABELS: Record<string, string> = {
  all: "全部用户",
  restricted: "仅开发者",
  users: "指定用户/组",
};

const ACTION_META: Record<string, ActionMeta> = {
  login: { label: "登录", risk: null },
  "login.failed": { label: "登录失败", risk: "danger" },
  "dashboard.create": { label: "新建报表", risk: null },
  "dashboard.save_version": { label: "保存报表版本", risk: null },
  "dashboard.rollback": { label: "回滚报表版本", risk: "warning" },
  "dashboard.transfer_owner": { label: "转移报表负责人", risk: "warning" },
  "dashboard.update_status": { label: "变更报表状态", risk: null },
  "dashboard.update_visibility": { label: "调整报表可见范围", risk: "warning" },
  "dashboard.prune_versions": { label: "清理历史版本", risk: null },
  "dashboard.share": { label: "生成分享链接", risk: null },
  "dashboard.share.update": { label: "更新分享链接", risk: null },
  "dashboard.share.revoke": { label: "撤销分享链接", risk: "warning" },
  "asset.save_version": { label: "保存报表资产", risk: null },
  "user.create": { label: "新建用户", risk: null },
  "user.import_wecom": { label: "导入企微用户", risk: null },
  "user.update": { label: "修改用户", risk: null },
  "user.delete": { label: "删除用户", risk: "danger" },
  "user.reset_password": { label: "重置密码", risk: "warning" },
  "user.update_roles": { label: "调整用户角色", risk: "warning" },
  "user.update_attributes": { label: "调整数据权限", risk: null },
  "department.sync": { label: "同步部门", risk: null },
  "group.create": { label: "新建用户组", risk: null },
  "group.update": { label: "修改用户组", risk: null },
  "group.delete": { label: "删除用户组", risk: "warning" },
  "token.create": { label: "生成令牌", risk: null },
  "token.revoke": { label: "撤销令牌", risk: "warning" },
  "dev.query": { label: "SQL 试跑", risk: null },
  "workspace.write_file": { label: "写入报表文件", risk: null },
  "ai_model.create": { label: "新增 AI 模型", risk: null },
  "ai_model.update": { label: "修改 AI 模型", risk: null },
  "ai_model.delete": { label: "删除 AI 模型", risk: "warning" },
  "ai_insight.generate": { label: "生成 AI 点评", risk: null },
  "connection.create": { label: "新建数据连接", risk: null },
  "connection.update": { label: "修改数据连接", risk: null },
  "connection.delete": { label: "删除数据连接", risk: "warning" },
  "performance.update_default": { label: "修改默认查询超时", risk: null },
  "performance.update_report_timeout": { label: "修改报表查询超时", risk: null },
  "data_asset.sync": { label: "同步数据资产", risk: null },
  "data_asset.update_tags": { label: "更新资产标签", risk: null },
};

export function isDevAction(action: string): boolean {
  return action.startsWith("dev.") || action.startsWith("workspace.");
}

export function describeAction(action: string, detail?: string | null): ActionMeta {
  if (action === "dashboard.update_status") {
    const to = detailObject(detail)?.to;
    if (typeof to === "string" && STATUS_LABELS[to]) {
      return { label: to === "active" ? "上线报表" : "下线报表", risk: null };
    }
  }
  const known = ACTION_META[action];
  if (known) return known;
  if (action.startsWith("login.")) {
    const code = action.slice("login.".length);
    const provider = PROVIDER_LABELS[code];
    return { label: provider ? `${provider}登录` : "单点登录", risk: null };
  }
  return { label: action, risk: null };
}

export function detailObject(detail?: string | null): Record<string, unknown> | null {
  if (!detail) return null;
  const trimmed = detail.trim();
  if (!trimmed.startsWith("{")) return null;
  try {
    const parsed: unknown = JSON.parse(trimmed);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

function textField(obj: Record<string, unknown>, key: string): string | null {
  const value = obj[key];
  return typeof value === "string" && value ? value : null;
}

function numberOf(obj: Record<string, unknown>, key: string): number | null {
  const value = obj[key];
  return typeof value === "number" ? value : null;
}

export function formatSize(size: number): string {
  return size >= 1024 ? `${(size / 1024).toFixed(1)}KB` : `${size} 字符`;
}

/** 列表里的一句话摘要：长 SQL / JSON 不进表格，完整内容在右侧抽屉看 */
export function summarizeDetail(action: string, detail?: string | null): string {
  if (!detail) return "";
  const obj = detailObject(detail);
  if (!obj) return detail;
  const sql = textField(obj, "sql");
  if (sql !== null) {
    const parts = [`SQL ${sql.length} 字符`];
    const connection = textField(obj, "connection");
    if (connection) parts.push(connection);
    const rows = numberOf(obj, "row_count");
    if (rows !== null) parts.push(`返回 ${rows} 行`);
    const duration = numberOf(obj, "duration_ms");
    if (duration !== null) parts.push(`耗时 ${duration}ms`);
    return parts.join(" · ");
  }
  const file = textField(obj, "file");
  if (file !== null) {
    const size = numberOf(obj, "size");
    return `file: ${file}${size !== null ? `（${formatSize(size)}）` : ""}`;
  }
  const from = textField(obj, "from");
  const to = textField(obj, "to");
  if (from !== null && to !== null) {
    return `${STATUS_LABELS[from] ?? from} → ${STATUS_LABELS[to] ?? to}`;
  }
  const scope = textField(obj, "scope");
  if (scope !== null) {
    const targets = Array.isArray(obj.targets) ? obj.targets.length : 0;
    const label = VISIBILITY_SCOPE_LABELS[scope] ?? scope;
    return scope === "users" && targets > 0 ? `${label}（${targets} 项）` : label;
  }
  const name = textField(obj, "name");
  if (name !== null) {
    const members = numberOf(obj, "members");
    return members !== null ? `${name}（${members} 人）` : name;
  }
  const changed = Array.isArray(obj.changed)
    ? obj.changed.filter((item): item is string => typeof item === "string")
    : null;
  if (changed && changed.length > 0) return `改动：${changed.join("、")}`;
  const keep = numberOf(obj, "keep");
  const pruned = numberOf(obj, "pruned");
  if (keep !== null && pruned !== null) return `保留 ${keep} 个，清理 ${pruned} 个`;
  const model = textField(obj, "model");
  if (model !== null) {
    const rows = numberOf(obj, "rows");
    return rows !== null ? `模型 ${model} · ${rows} 行` : `模型 ${model}`;
  }
  const timeout = numberOf(obj, "query_timeout_seconds");
  if (timeout !== null) return `查询超时 ${timeout} 秒`;
  return compactJson(obj);
}

function compactJson(obj: Record<string, unknown>): string {
  const parts = Object.entries(obj).map(([key, value]) => {
    if (typeof value === "string") return `${key}=${value}`;
    if (typeof value === "number" || typeof value === "boolean") return `${key}=${value}`;
    return `${key}=${JSON.stringify(value)}`;
  });
  return parts.join("，");
}

/** 抽屉里格式化后的详情文本（JSON 缩进；其余原样） */
export function formatDetail(detail?: string | null): { kind: "json" | "text"; text: string } {
  if (!detail) return { kind: "text", text: "无详情" };
  const obj = detailObject(detail);
  if (obj) return { kind: "json", text: JSON.stringify(obj, null, 2) };
  return { kind: "text", text: detail };
}

export function extractSql(detail?: string | null): string | null {
  const obj = detailObject(detail);
  return obj ? textField(obj, "sql") : null;
}

/** 对象列的可读化前缀：按动作族推断对象类型 */
export function targetKind(action: string): string | null {
  if (action.startsWith("dashboard.") || action.startsWith("asset.")) return "报表";
  if (action.startsWith("user.")) return "用户";
  if (action.startsWith("group.")) return "用户组";
  if (action.startsWith("department.")) return "部门";
  if (action.startsWith("token.")) return "令牌";
  if (action.startsWith("connection.")) return "数据连接";
  if (action.startsWith("ai_model.")) return "AI 模型";
  if (action.startsWith("ai_insight.")) return "AI 点评";
  if (action.startsWith("performance.")) return "性能";
  if (action.startsWith("data_asset.")) return "数据资产";
  if (action.startsWith("dev.")) return "开发调试";
  if (action.startsWith("login")) return "登录账号";
  return null;
}
