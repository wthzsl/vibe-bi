/**
 * 平台 API 封装：统一带 token、统一错误类型。
 * 浏览器只发 report_id/query_id/params，SQL 永远在服务端。
 */
// 未显式配置时：开发态连本地后端；构建产物走同源相对路径，
// 子路径部署时带上 build base（/vibe-bi -> /vibe-bi/api/...）
const BASE =
  (import.meta.env.VITE_API_BASE as string | undefined) ??
  (import.meta.env.DEV ? "http://127.0.0.1:8000" : import.meta.env.BASE_URL.replace(/\/$/, ""));

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export interface Profile {
  id: number;
  name: string;
  external_id: string;
  department: string | null;
  roles: string[];
  attributes: Record<string, string>;
}

// 登录方式：password = 账号密码表单；redirect = 跳转式 SSO（企微等）
export interface AuthProviderInfo {
  code: string;
  label: string;
  kind: "password" | "redirect";
}

// 对外状态只有两种：active = 已上线；其余（offline、archived）一律显示已下线
export type DashboardStatus = "active" | "offline" | "archived";

export interface DashboardSummary {
  report_key: string;
  name: string;
  status: string;
  owner_id: number | null;
  owner_name?: string | null;
  visibility_scope: string;
  visibility_count?: number;
  current_version: number | null;
  updated_at: string | null;
  is_favorite?: boolean;
}

// 可见范围：all = 全员可见；restricted = 仅开发者和管理员；users = 默认 + 指定用户
export type VisibilityScope = "all" | "restricted" | "users";

// 选人候选项：只含可见范围需要的字段
export interface UserOption {
  id: number;
  name: string;
  employee_id: string;
  department: string | null;
}

export interface VisibilityInfo {
  scope: string;
  targets: string[];
  users: UserOption[];
}

// 用户组：可见范围里一次授权给整组成员（targets 里写作 "group:<组id>"）
export interface GroupOption {
  id: number;
  name: string;
  member_count: number;
}

export interface AdminGroup extends GroupOption {
  members: UserOption[];
}

// 版本快照：后端只保留最近几个（平台留存策略），is_current 标记的是当前线上版本
export interface VersionItem {
  id: number;
  version: number;
  note: string | null;
  created_by: number | null;
  created_at: string | null;
  is_current: boolean;
}

export interface DashboardDetail {
  report_key: string;
  name: string;
  status: string;
  visibility_scope: string;
  // 为 null 表示还没有保存过版本；保存后保存版本指针，作者/管理员可预览
  current_version: VersionItem | null;
  config: Record<string, unknown> | null;
}

export interface AssetPayload {
  report_key: string;
  entry: string;
  html: string;
  manifest: Record<string, unknown>;
}

// 分享链接：免登录只读页面（给帆软报表目录等外部系统挂外部链接用）
export interface ShareCreated {
  token: string;
  mode: string;
  expires_at: string | null;
  // 报表累计访问次数（打开报表页或分享页都计入）
  view_count: number;
  // 对外完整链接（后端配置 SHARE_BASE_URL 时给出，门户与分享页分端口部署用）
  url: string | null;
}

export interface SharedReport {
  report_key: string;
  name: string;
  entry: string;
  html: string;
  manifest: Record<string, unknown>;
  expires_at: string | null;
}

export interface AdminUser {
  id: number;
  name: string;
  external_id: string;
  department: string | null;
  status: string;
  roles: string[];
  attributes?: Record<string, string>;
}

export interface RoleItem {
  id: number;
  code: string;
  name: string;
}

export interface WecomImportResult {
  members: number;
  created: number;
  skipped: number;
  dry_run: boolean;
}

// 部门字典：代码与名称的映射，数据由 Doris 组织维表同步
export interface DepartmentItem {
  code: string;
  name: string;
}

// 数据资产：一张表一条资产，tags 为自由标签列表
export interface DataAssetItem {
  id: number;
  datasource: string;
  database: string;
  table: string;
  comment: string;
  tags: string[];
  active: boolean;
  synced_at: string | null;
}

export interface DataAssetSyncResult {
  total: number;
  added: number;
  updated: number;
  inactive: number;
}

// 数据连接：SQL 绑定到连接名；密码只写不读
export interface DataConnectionItem {
  id: number;
  name: string;
  type: "doris" | "oracle";
  host: string;
  port: number;
  database: string;
  username: string;
  is_default: boolean;
  enabled: boolean;
  has_password: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface DataConnectionPayload {
  name?: string;
  type?: "doris" | "oracle";
  host: string;
  port?: number;
  database: string;
  username: string;
  password?: string;
  is_default: boolean;
  enabled: boolean;
}

// AI 模型：管理员维护的 OpenAI 兼容模型，AI 点评使用默认且启用的模型；密钥只写不读
export interface AiModelItem {
  id: number;
  name: string;
  base_url: string;
  model: string;
  is_default: boolean;
  enabled: boolean;
  has_api_key: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface AiModelPayload {
  name: string;
  base_url: string;
  model: string;
  api_key?: string;
  is_default: boolean;
  enabled: boolean;
}

export interface AiModelProbePayload {
  model_id?: number;
  base_url: string;
  model: string;
  api_key?: string;
}

// 性能管理：全局默认查询超时 + 报表单独超时设置
export interface PerformanceReportItem {
  report_key: string;
  name: string;
  status: string;
  query_timeout_seconds: number | null;
}

export interface PerformanceOverview {
  default_query_timeout_seconds: number;
  min_query_timeout_seconds: number;
  max_query_timeout_seconds: number;
  reports: PerformanceReportItem[];
}

// AI 点评结果：text 为文字解读，model 为实际使用的模型名
export interface InsightResult {
  text: string;
  model: string;
  cache_hit: boolean;
  generated_at: string;
}

export interface AuditItem {
  id: number;
  user_id: number | null;
  action: string;
  target: string | null;
  detail: string | null;
  created_at: string | null;
}

export interface AuditFilters {
  category?: string;
  action?: string;
  user_id?: number;
  target?: string;
  q?: string;
  start?: string;
  end?: string;
}

export interface AuditPage {
  items: AuditItem[];
  total: number;
}

export interface AuditCategoryCount {
  category: string;
  count: number;
}

export interface AuditActionCount {
  action: string;
  count: number;
}

export interface AuditUserCount {
  user_id: number | null;
  name: string;
  count: number;
}

export interface AuditDayCount {
  date: string;
  count: number;
}

export interface AuditKpiValue {
  value: number;
  previous: number | null;
}

export interface AuditKpis {
  active_reports: AuditKpiValue;
  report_opens: AuditKpiValue;
  report_queries: AuditKpiValue;
  active_users: AuditKpiValue;
  login_failures: AuditKpiValue;
  online_users: AuditKpiValue;
  daily_avg_visits: AuditKpiValue;
}

export interface AuditReportCount {
  report_key: string;
  name: string;
  count: number;
}

export interface AuditUsageDay {
  date: string;
  opens: number;
  dev: number;
}

export interface AuditStats {
  total: number;
  by_category: AuditCategoryCount[];
  top_actions: AuditActionCount[];
  top_dev_actions?: AuditActionCount[];
  top_reports?: AuditReportCount[];
  by_user: AuditUserCount[];
  by_day: AuditDayCount[];
  usage_by_day?: AuditUsageDay[];
  kpis?: AuditKpis;
}

export interface UsageKpis {
  active_reports: AuditKpiValue;
  report_opens: AuditKpiValue;
  open_users: AuditKpiValue;
  report_queries: AuditKpiValue;
}

export interface UsageDay {
  date: string;
  opens: number;
  queries: number;
}

export interface UsageReportRow {
  report_key: string;
  name: string;
  opens: number;
  users: number;
  queries: number;
}

export interface UsageOverview {
  kpis: UsageKpis;
  by_day: UsageDay[];
  reports: UsageReportRow[];
}

export interface UsageEventItem {
  id: number;
  report_key: string;
  report_name: string;
  user_id: number | null;
  source: string;
  created_at: string | null;
}

export interface UsageEventPage {
  items: UsageEventItem[];
  total: number;
}

export interface UsageFilters {
  report_key?: string;
  start?: string;
  end?: string;
}

export interface ApiToken {
  id: number;
  name: string;
  display_prefix: string;
  status: "active" | "revoked" | "expired";
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string | null;
}

export interface ApiMcpConfig {
  type: string;
  url: string;
  headers: Record<string, string>;
}

export interface ApiTokenCreated extends ApiToken {
  token: string;
  mcp_config: ApiMcpConfig;
}

const TOKEN_KEY = "vibe_portal_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string> | undefined),
  };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    // fetch 只有网络层失败才 reject，浏览器会给出英文原文，统一转成用户能懂的文案
    throw new ApiError(0, "网络异常，请检查网络连接后重试");
  }
  if (!response.ok) {
    let detail = `请求失败（HTTP ${response.status}）`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* 非 JSON 错误体，保留默认文案 */
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function auditQueryString(params: object): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
      query.set(key, String(value));
    }
  }
  return query.toString();
}

export const api = {
  async login(employeeId: string, password: string): Promise<string> {
    const body = await request<{ access_token: string }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ employee_id: employeeId, password }),
    });
    setToken(body.access_token);
    return body.access_token;
  },

  authProviders: () => request<AuthProviderInfo[]>("/api/auth/providers"),

  oauthAuthorize: (provider: string) =>
    request<{ authorize_url: string }>(`/api/auth/oauth/${provider}/authorize`),

  me: () => request<Profile>("/api/auth/me"),

  async logout(): Promise<void> {
    setToken(null);
  },

  // 目录默认不返回已归档（软删除）报表；需要时用 ?include_archived=true
  listDashboards: () => request<DashboardSummary[]>("/api/dashboards"),

  getDashboard: (key: string) => request<DashboardDetail>(`/api/dashboards/${key}`),

  favoriteReport: (key: string) =>
    request<void>(`/api/dashboards/${key}/favorite`, { method: "PUT" }),

  unfavoriteReport: (key: string) =>
    request<void>(`/api/dashboards/${key}/favorite`, { method: "DELETE" }),

  getAsset: (key: string) => request<AssetPayload>(`/api/dashboards/${key}/asset`),

  async query(
    reportId: string,
    queryId: string,
    params: Record<string, unknown>,
  ): Promise<Record<string, unknown>[]> {
    const body = await request<{ rows: Record<string, unknown>[] }>("/api/query", {
      method: "POST",
      body: JSON.stringify({ report_id: reportId, query_id: queryId, params }),
    });
    return body.rows ?? [];
  },

  // AI 点评：按当前筛选条件让默认模型解读报表汇总数据（只读、走同一套行级权限）
  insight: (reportId: string, params: Record<string, unknown>) =>
    request<InsightResult>("/api/insight", {
      method: "POST",
      body: JSON.stringify({ report_id: reportId, params }),
    }),

  async exportCsv(
    reportId: string,
    queryId: string,
    params: Record<string, unknown>,
  ): Promise<Blob> {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(`${BASE}/api/query/export/csv`, {
      method: "POST",
      headers,
      body: JSON.stringify({ report_id: reportId, query_id: queryId, params }),
    });
    if (!response.ok) {
      let detail = `导出失败（HTTP ${response.status}）`;
      try {
        const body = await response.json();
        if (typeof body?.detail === "string") detail = body.detail;
      } catch {
        /* 非 JSON 错误体，保留默认文案 */
      }
      throw new ApiError(response.status, detail);
    }
    return await response.blob();
  },

  adminUsers: () => request<AdminUser[]>("/api/admin/users"),
  adminRoles: () => request<RoleItem[]>("/api/admin/roles"),
  listGroups: () => request<GroupOption[]>("/api/groups"),
  adminGroups: () => request<AdminGroup[]>("/api/admin/groups"),
  adminCreateGroup: (payload: { name: string; user_ids: number[] }) =>
    request<AdminGroup>("/api/admin/groups", { method: "POST", body: JSON.stringify(payload) }),
  adminUpdateGroup: (groupId: number, payload: { name: string; user_ids: number[] }) =>
    request<AdminGroup>(`/api/admin/groups/${groupId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  adminDeleteGroup: (groupId: number) =>
    request<void>(`/api/admin/groups/${groupId}`, { method: "DELETE" }),
  adminCreateUser: (payload: {
    employee_id: string;
    password: string;
    name?: string;
    department?: string;
    role: string;
    data_scope?: string;
  }) => request<AdminUser>("/api/admin/users", { method: "POST", body: JSON.stringify(payload) }),
  adminImportWecomUsers: (dryRun = false) =>
    request<WecomImportResult>("/api/admin/users/import-wecom", {
      method: "POST",
      body: JSON.stringify({ dry_run: dryRun }),
    }),
  adminResetPassword: (userId: number, password: string) =>
    request<AdminUser>(`/api/admin/users/${userId}/password`, {
      method: "PATCH",
      body: JSON.stringify({ password }),
    }),
  adminUpdateRole: (userId: number, role: string) =>
    request<AdminUser>(`/api/admin/users/${userId}/roles`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),
  adminUpdateUser: (
    userId: number,
    payload: { name?: string; department?: string; employee_id?: string },
  ) =>
    request<AdminUser>(`/api/admin/users/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  adminDeleteUser: (userId: number) =>
    request<void>(`/api/admin/users/${userId}`, { method: "DELETE" }),
  adminUpdateAttributes: (userId: number, attributes: Record<string, string>) =>
    request<{ user_id: number; attributes: Record<string, string> }>(
      `/api/admin/users/${userId}/attributes`,
      { method: "PUT", body: JSON.stringify({ attributes }) },
    ),
  adminDepartments: () => request<DepartmentItem[]>("/api/admin/departments"),
  adminAssetTags: () => request<string[]>("/api/admin/asset-tags"),
  adminConnections: () =>
    request<{ items: DataConnectionItem[]; total: number }>("/api/admin/connections"),
  adminCreateConnection: (payload: DataConnectionPayload) =>
    request<DataConnectionItem>("/api/admin/connections", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  adminUpdateConnection: (id: number, payload: Omit<DataConnectionPayload, "name" | "type">) =>
    request<DataConnectionItem>(`/api/admin/connections/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  adminDeleteConnection: (id: number) =>
    request<void>(`/api/admin/connections/${id}`, { method: "DELETE" }),
  adminTestConnection: (id: number) =>
    request<{ ok: boolean; message: string }>(`/api/admin/connections/${id}/test`, {
      method: "POST",
    }),
  adminProbeConnection: (payload: {
    connection_id?: number;
    type: "doris" | "oracle";
    host: string;
    port?: number;
    database: string;
    username: string;
    password?: string;
  }) =>
    request<{ ok: boolean; message: string }>("/api/admin/connections/probe", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  adminAiModels: () => request<{ items: AiModelItem[]; total: number }>("/api/admin/ai-models"),
  adminCreateAiModel: (payload: AiModelPayload) =>
    request<AiModelItem>("/api/admin/ai-models", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  adminUpdateAiModel: (id: number, payload: Partial<AiModelPayload>) =>
    request<AiModelItem>(`/api/admin/ai-models/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  adminDeleteAiModel: (id: number) =>
    request<void>(`/api/admin/ai-models/${id}`, { method: "DELETE" }),
  adminTestAiModel: (id: number) =>
    request<{ ok: boolean; message: string }>(`/api/admin/ai-models/${id}/test`, {
      method: "POST",
    }),
  adminProbeAiModel: (payload: AiModelProbePayload) =>
    request<{ ok: boolean; message: string }>("/api/admin/ai-models/probe", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  adminPerformance: () => request<PerformanceOverview>("/api/admin/performance"),
  adminUpdateDefaultTimeout: (queryTimeoutSeconds: number) =>
    request<{ default_query_timeout_seconds: number }>("/api/admin/performance/default", {
      method: "PUT",
      body: JSON.stringify({ query_timeout_seconds: queryTimeoutSeconds }),
    }),
  adminUpdateReportTimeout: (reportKey: string, queryTimeoutSeconds: number | null) =>
    request<PerformanceReportItem>(
      `/api/admin/performance/reports/${encodeURIComponent(reportKey)}`,
      {
        method: "PUT",
        body: JSON.stringify({ query_timeout_seconds: queryTimeoutSeconds }),
      },
    ),
  adminDataAssets: (
    params: { keyword?: string; include_inactive?: boolean; connection?: string } = {},
  ) =>
    request<{ items: DataAssetItem[]; total: number }>(
      `/api/admin/data-assets?${auditQueryString(params)}`,
    ),
  adminSyncDataAssets: (connection?: string) =>
    request<DataAssetSyncResult>(
      `/api/admin/data-assets/sync${connection ? `?${auditQueryString({ connection })}` : ""}`,
      { method: "POST" },
    ),
  adminUpdateAssetTags: (
    tables: { database: string; table: string; connection?: string }[],
    tags: string[],
  ) =>
    request<{ updated: number; tags: string[] }>("/api/admin/data-assets/tags", {
      method: "PUT",
      body: JSON.stringify({ tables, tags }),
    }),
  adminAudit: (params: AuditFilters & { limit?: number; offset?: number } = {}) =>
    request<AuditPage>(`/api/admin/audit?${auditQueryString(params)}`),
  adminAuditStats: (filters: AuditFilters = {}) =>
    request<AuditStats>(`/api/admin/audit/stats?${auditQueryString(filters)}`),
  adminUsageOverview: (filters: UsageFilters = {}) =>
    request<UsageOverview>(`/api/admin/usage/overview?${auditQueryString(filters)}`),
  adminUsageEvents: (params: UsageFilters & { limit?: number; offset?: number } = {}) =>
    request<UsageEventPage>(`/api/admin/usage/events?${auditQueryString(params)}`),
  adminAuditExport: async (filters: AuditFilters = {}): Promise<Blob> => {
    const headers: Record<string, string> = {};
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(`${BASE}/api/admin/audit/export?${auditQueryString(filters)}`, {
      headers,
    });
    if (!response.ok) {
      let detail = `导出失败（HTTP ${response.status}）`;
      try {
        const body = await response.json();
        if (typeof body?.detail === "string") detail = body.detail;
      } catch {
        /* 非 JSON 错误体，保留默认文案 */
      }
      throw new ApiError(response.status, detail);
    }
    return await response.blob();
  },

  listTokens: () => request<ApiToken[]>("/api/tokens"),

  createToken: (payload: { name: string; expires_days: number | null }) =>
    request<ApiTokenCreated>("/api/tokens", { method: "POST", body: JSON.stringify(payload) }),

  revokeToken: (id: number) =>
    request<{ id: number; status: string }>(`/api/tokens/${id}`, { method: "DELETE" }),

  // 当前有效分享链接；没有（或已过期）返回 null
  currentShare: (key: string) => request<ShareCreated | null>(`/api/dashboards/${key}/share`),

  // 生成或更新分享链接：每份报表只有一条，已有则原地改有效期；取数按生成人权限执行，不支持导出
  saveShare: (key: string, expiresInHours: number) =>
    request<ShareCreated>(`/api/dashboards/${key}/share`, {
      method: "POST",
      body: JSON.stringify({ expires_in_hours: expiresInHours }),
    }),

  getShare: (token: string) => request<SharedReport>(`/api/shares/${token}`),

  // 撤销当前分享链接：撤销后打开即失效
  revokeShare: (key: string) => request<void>(`/api/dashboards/${key}/share`, { method: "DELETE" }),

  async shareQuery(
    token: string,
    reportId: string,
    queryId: string,
    params: Record<string, unknown>,
  ): Promise<Record<string, unknown>[]> {
    const body = await request<{ rows: Record<string, unknown>[] }>(`/api/shares/${token}/query`, {
      method: "POST",
      body: JSON.stringify({ report_id: reportId, query_id: queryId, params }),
    });
    return body.rows ?? [];
  },

  searchUsers: (q: string, developerOnly = false) =>
    request<UserOption[]>(
      `/api/users/search?q=${encodeURIComponent(q)}${developerOnly ? "&developer_only=true" : ""}`,
    ),

  transferOwner: (key: string, userId: number) =>
    request<DashboardDetail>(`/api/dashboards/${key}/transfer-owner`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    }),

  getVisibility: (key: string) => request<VisibilityInfo>(`/api/dashboards/${key}/visibility`),

  updateVisibility: (key: string, scope: VisibilityScope, targets: string[]) =>
    request<DashboardDetail>(`/api/dashboards/${key}/visibility`, {
      method: "PUT",
      body: JSON.stringify({ scope, targets }),
    }),

  updateStatus: (key: string, status: DashboardStatus, note?: string) =>
    request<DashboardDetail>(`/api/dashboards/${key}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, note }),
    }),

  // 版本列表（仅作者本人与 admin 有权调）：按版本号从新到旧
  listVersions: (key: string) => request<VersionItem[]>(`/api/dashboards/${key}/versions`),

  // 回滚：把目标版本的配置复制成新版本号并立即生效（已上线会覆盖线上内容，状态不变）
  rollback: (key: string, versionId: number, note?: string) =>
    request<DashboardDetail>(`/api/dashboards/${key}/rollback`, {
      method: "POST",
      body: JSON.stringify({ version_id: versionId, note }),
    }),
};

export { BASE as API_BASE };
