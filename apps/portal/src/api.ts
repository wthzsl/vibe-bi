/**
 * 平台 API 封装：统一带 token、统一错误类型。
 * 浏览器只发 report_id/query_id/params，SQL 永远在服务端。
 */
// 未显式配置时：开发态连本地后端，构建产物走同源相对路径（/api/...）
const BASE =
  (import.meta.env.VITE_API_BASE as string | undefined) ??
  (import.meta.env.DEV ? "http://127.0.0.1:8000" : "");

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

// 对外状态只有两种：active + 有版本 = 已上线；其余（未发布/offline/archived）都显示已下线
export type DashboardStatus = "active" | "offline" | "archived";

export interface DashboardSummary {
  report_key: string;
  name: string;
  status: string;
  owner_id: number | null;
  owner_name?: string | null;
  visibility_scope: string;
  current_version: number | null;
  updated_at: string | null;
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
  // 为 null 表示未发布（草稿）：作者/管理员可预览，业务用户不可见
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
}

// 集中管理用的分享链接条目
export interface ShareListItem {
  id: number;
  token: string;
  report_key: string;
  report_name: string;
  created_by: number | null;
  created_by_name: string | null;
  // 生成人的数据范围：ALL 表示全量
  creator_scope: string | null;
  expires_at: string | null;
  created_at: string | null;
  visit_count: number;
  last_visited_at: string | null;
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

// 部门字典：代码与名称的映射，数据由 Doris 组织维表同步
export interface DepartmentItem {
  code: string;
  name: string;
}

export interface AuditItem {
  id: number;
  user_id: number | null;
  action: string;
  target: string | null;
  detail: string | null;
  created_at: string | null;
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

  const response = await fetch(`${BASE}${path}`, { ...init, headers });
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

export const api = {
  async login(employeeId: string, password: string): Promise<string> {
    const body = await request<{ access_token: string }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ employee_id: employeeId, password }),
    });
    setToken(body.access_token);
    return body.access_token;
  },

  me: () => request<Profile>("/api/auth/me"),

  async logout(): Promise<void> {
    setToken(null);
  },

  // 目录默认不返回已归档（软删除）报表；需要时用 ?include_archived=true
  listDashboards: () => request<DashboardSummary[]>("/api/dashboards"),

  getDashboard: (key: string) => request<DashboardDetail>(`/api/dashboards/${key}`),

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
  adminCreateUser: (payload: {
    employee_id: string;
    password: string;
    name?: string;
    department?: string;
    role: string;
    data_scope?: string;
  }) => request<AdminUser>("/api/admin/users", { method: "POST", body: JSON.stringify(payload) }),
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
  adminSyncDepartments: () =>
    request<{ synced: number }>("/api/admin/departments/sync", { method: "POST" }),
  adminAudit: (limit = 50) => request<AuditItem[]>(`/api/admin/audit?limit=${limit}`),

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

  // 分享链接治理：开发者看自己的，admin 看全部；撤销后打开即失效
  listShares: () => request<ShareListItem[]>("/api/shares"),

  revokeShare: (id: number) => request<void>(`/api/shares/${id}`, { method: "DELETE" }),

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

  updateVisibility: (key: string, scope: string, targets: string[]) =>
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

  // 上线：把最新版本（或指定版本）设为线上版本
  publish: (key: string, versionId?: number) =>
    request<DashboardDetail>(`/api/dashboards/${key}/publish`, {
      method: "POST",
      body: JSON.stringify({ version_id: versionId ?? null }),
    }),

  // 回滚：把目标版本的配置复制成新版本号并立即上线（历史链只追加）
  rollback: (key: string, versionId: number, note?: string) =>
    request<DashboardDetail>(`/api/dashboards/${key}/rollback`, {
      method: "POST",
      body: JSON.stringify({ version_id: versionId, note }),
    }),
};

export { BASE as API_BASE };
