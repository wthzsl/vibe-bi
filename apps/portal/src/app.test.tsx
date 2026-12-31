/**
 * 门户验收（M7）：路由守卫、Mock 登录、目录 → 报表渲染、403、admin 菜单。
 */
import { App as AntApp } from "antd";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, type Location } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { api, ApiError } from "./api";
import { formatRelative } from "./time";

const TOKEN_KEY = "vibe_portal_token";

const SUMMARY = {
  report_key: "sales_overview",
  name: "销售月度概览",
  status: "active",
  visibility_scope: "all",
  current_version: 1,
  updated_at: null,
};

const CONFIG = {
  id: "sales_overview",
  name: "销售月度概览",
  theme: "corporate-blue",
  filters: [{ key: "month", type: "date", label: "统计月份", default: "2026-10" }],
  queries: { q_kpi: { sql: "select 1", params: ["month"] } },
  components: [
    {
      id: "kpi",
      type: "kpi-row",
      items: [
        { label: "销售总额", query: "q_kpi", field: "total_amt", format: "number" },
        { label: "订单数", query: "q_kpi", field: "order_count", format: "number" },
      ],
    },
  ],
};

// 自包含 HTML 资产：页面运行时只通过 window.vibeQuery 取数，不内嵌数据/不写 SQL
const ASSET_HTML =
  '<!doctype html><html><head><meta charset="utf-8"></head>' +
  '<body><div id="kpi">加载中</div><script>\n' +
  'window.vibeQuery("q_kpi", { month: "2026-10" }).then(function (rows) {\n' +
  '  document.getElementById("kpi").textContent = String(rows[0].total_amt);\n' +
  "});\n" +
  "</script></body></html>";

const MANIFEST = {
  id: "sales_overview",
  name: "销售月度概览",
  entry: "index.html",
  models: ["ads.example_sales"],
  queries: { q_kpi: { sql: "select 1", params: ["month"] } },
  export: { enabled: true, queries: ["q_kpi"] },
};

vi.mock("./api", () => {
  const viewer = {
    id: 2,
    name: "viewer1",
    external_id: "viewer1",
    department: "D001",
    roles: ["viewer"],
    attributes: { org_code: "D001" },
  };
  const admin = {
    id: 1,
    name: "dev-admin",
    external_id: "dev-admin",
    department: null,
    roles: ["admin"],
    attributes: {},
  };

  const api = {
    login: vi.fn(async (username: string) => {
      localStorage.setItem("vibe_portal_token", `tok-${username}`);
      return `tok-${username}`;
    }),
    me: vi.fn(async () =>
      (localStorage.getItem("vibe_portal_token") ?? "").includes("admin") ? admin : viewer,
    ),
    logout: vi.fn(async () => {
      localStorage.removeItem("vibe_portal_token");
    }),
    authProviders: vi.fn(async () => [
      { code: "local", label: "账号密码", kind: "password" },
      { code: "wecom", label: "企业微信", kind: "redirect" },
    ]),
    oauthAuthorize: vi.fn(async () => ({ authorize_url: "https://wecom.example/authorize" })),
    listDashboards: vi.fn(async () => [
      {
        report_key: "sales_overview",
        name: "销售月度概览",
        status: "active",
        owner_id: 2,
        owner_name: "示例负责人",
        visibility_scope: "all",
        current_version: 1,
        updated_at: "2026-12-01T09:30:00",
      },
    ]),
    getDashboard: vi.fn(async () => ({
      report_key: "sales_overview",
      name: "销售月度概览",
      status: "active",
      visibility_scope: "all",
      config: CONFIG,
    })),
    favoriteReport: vi.fn(async () => undefined),
    unfavoriteReport: vi.fn(async () => undefined),
    getAsset: vi.fn(async () => ({
      report_key: "sales_overview",
      entry: "index.html",
      html: ASSET_HTML,
      manifest: MANIFEST,
    })),
    query: vi.fn(async (_reportId: string, queryId: string) =>
      queryId === "q_kpi" ? [{ total_amt: 1286, order_count: 1210 }] : [],
    ),
    exportCsv: vi.fn(async () => new Blob(["\ufeff部门,金额\nD001,1286\n"], { type: "text/csv" })),
    adminUsers: vi.fn(async () => []),
    adminRoles: vi.fn(async () => []),
    listGroups: vi.fn(async () => []),
    adminGroups: vi.fn(async () => []),
    adminCreateGroup: vi.fn(async () => undefined),
    adminUpdateGroup: vi.fn(async () => undefined),
    adminDeleteGroup: vi.fn(async () => undefined),
    adminAudit: vi.fn(async () => ({ items: [], total: 0 })),
    adminAuditStats: vi.fn(async () => ({
      total: 0,
      by_category: [],
      top_actions: [],
      by_user: [],
      by_day: [],
    })),
    adminAuditExport: vi.fn(
      async () => new Blob(["时间,操作人ID,动作,对象,详情\n"], { type: "text/csv" }),
    ),
    adminUsageOverview: vi.fn(async () => ({
      kpis: {
        active_reports: { value: 0, previous: null },
        report_opens: { value: 0, previous: null },
        open_users: { value: 0, previous: null },
        report_queries: { value: 0, previous: null },
      },
      by_day: [],
      reports: [],
    })),
    adminUsageEvents: vi.fn(async () => ({ items: [], total: 0 })),
    adminUpdateRoles: vi.fn(async () => undefined),
    adminUpdateUser: vi.fn(async () => undefined),
    adminDepartments: vi.fn(async () => [{ code: "D001", name: "旧部门" }]),
    adminAssetTags: vi.fn(async () => ["核心指标", "财务"]),
    adminConnections: vi.fn(async () => ({
      items: [
        {
          id: 1,
          name: "doris",
          type: "doris" as const,
          host: "127.0.0.1",
          port: 9030,
          database: "dw",
          username: "readonly",
          is_default: true,
          enabled: true,
          has_password: true,
          created_at: null,
          updated_at: null,
        },
      ],
      total: 1,
    })),
    adminCreateConnection: vi.fn(async () => ({
      id: 2,
      name: "ora_hr",
      type: "oracle" as const,
      host: "127.0.0.1",
      port: 1521,
      database: "ORCLPDB1",
      username: "readonly",
      is_default: false,
      enabled: true,
      has_password: true,
      created_at: null,
      updated_at: null,
    })),
    adminUpdateConnection: vi.fn(async () => undefined),
    adminDeleteConnection: vi.fn(async () => undefined),
    adminTestConnection: vi.fn(async () => ({ ok: true, message: "连接成功" })),
    adminProbeConnection: vi.fn(async () => ({ ok: true, message: "连接成功" })),
    adminAiModels: vi.fn(async () => ({
      items: [
        {
          id: 1,
          name: "local_qwen",
          base_url: "http://127.0.0.1:11434/v1",
          model: "qwen2.5:7b",
          is_default: true,
          enabled: true,
          has_api_key: false,
          created_at: null,
          updated_at: null,
        },
      ],
      total: 1,
    })),
    adminCreateAiModel: vi.fn(async () => undefined),
    adminUpdateAiModel: vi.fn(async () => undefined),
    adminDeleteAiModel: vi.fn(async () => undefined),
    adminTestAiModel: vi.fn(async () => ({ ok: true, message: "连接成功，模型回复：pong" })),
    adminProbeAiModel: vi.fn(async () => ({ ok: true, message: "连接成功，模型回复：pong" })),
    adminPerformance: vi.fn(async () => ({
      default_query_timeout_seconds: 60,
      min_query_timeout_seconds: 1,
      max_query_timeout_seconds: 3600,
      reports: [
        {
          report_key: "sales_overview",
          name: "销售月度概览",
          status: "active",
          query_timeout_seconds: null,
        },
      ],
    })),
    adminUpdateDefaultTimeout: vi.fn(async (seconds: number) => ({
      default_query_timeout_seconds: seconds,
    })),
    adminUpdateReportTimeout: vi.fn(async (reportKey: string, seconds: number | null) => ({
      report_key: reportKey,
      name: "销售月度概览",
      status: "active",
      query_timeout_seconds: seconds,
    })),
    insight: vi.fn(async () => ({
      text: "示例点评：D001 合计 120，本期无异常。",
      model: "qwen2.5:7b",
      cache_hit: false,
      generated_at: "2026-12-22T09:00:00+00:00",
    })),
    adminDataAssets: vi.fn(async () => ({
      items: [],
      total: 0,
    })),
    adminSyncDataAssets: vi.fn(async () => ({ total: 0, added: 0, updated: 0, inactive: 0 })),
    adminUpdateAssetTags: vi.fn(async (_tables: unknown, tags: string[]) => ({
      updated: 1,
      tags,
    })),
    adminDeleteUser: vi.fn(async () => undefined),
    adminUpdateAttributes: vi.fn(async () => undefined),
    adminCreateUser: vi.fn(async () => undefined),
    adminImportWecomUsers: vi.fn(async () => ({
      members: 0,
      created: 0,
      skipped: 0,
      dry_run: false,
    })),
    adminResetPassword: vi.fn(async () => undefined),
    listTokens: vi.fn(async () => [
      {
        id: 1,
        name: "笔记本",
        display_prefix: "vbt_active1",
        status: "active",
        expires_at: null,
        last_used_at: null,
        created_at: "2026-12-01T09:00:00",
      },
      {
        id: 2,
        name: "旧笔记本",
        display_prefix: "vbt_revoked",
        status: "revoked",
        expires_at: null,
        last_used_at: null,
        created_at: "2026-11-01T09:00:00",
      },
    ]),
    createToken: vi.fn(async () => ({
      id: 3,
      name: "新令牌",
      display_prefix: "vbt_newtoken",
      status: "active",
      expires_at: null,
      last_used_at: null,
      created_at: null,
      token: "vbt_newtoken-plain",
      mcp_config: {
        type: "http",
        url: "http://api.test/mcp",
        headers: { Authorization: "Bearer vbt_newtoken-plain" },
      },
    })),
    revokeToken: vi.fn(async () => undefined),
    searchUsers: vi.fn(async () => []),
    getVisibility: vi.fn(async () => ({ scope: "restricted", targets: [], users: [] })),
    updateVisibility: vi.fn(async () => undefined),
    updateStatus: vi.fn(async () => undefined),
    listVersions: vi.fn(async () => [
      {
        id: 11,
        version: 2,
        note: "改标题",
        created_by: 2,
        created_at: "2026-11-01T09:00:00",
        is_current: true,
      },
      {
        id: 10,
        version: 1,
        note: "init",
        created_by: 2,
        created_at: "2026-10-20T09:00:00",
        is_current: false,
      },
    ]),
    rollback: vi.fn(async () => undefined),
    currentShare: vi.fn(async () => null),
    saveShare: vi.fn(async () => ({
      token: "share-token-1",
      mode: "link",
      expires_at: "2026-12-03T09:00:00",
      view_count: 0,
      url: null,
    })),
    getShare: vi.fn(async () => ({
      report_key: "sales_overview",
      name: "销售月度概览",
      entry: "index.html",
      html: ASSET_HTML,
      manifest: MANIFEST,
      expires_at: "2026-12-03T09:00:00",
    })),
    shareQuery: vi.fn(async (_token: string, _reportId: string, queryId: string) =>
      queryId === "q_kpi" ? [{ total_amt: 1286, order_count: 1210 }] : [],
    ),
    revokeShare: vi.fn(async () => undefined),
  };

  class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  }

  return {
    API_BASE: "http://api.test",
    ApiError,
    api,
    getToken: () => localStorage.getItem("vibe_portal_token"),
    setToken: (token: string | null) => {
      if (token) localStorage.setItem("vibe_portal_token", token);
      else localStorage.removeItem("vibe_portal_token");
    },
  };
});

function renderAt(entry: string | Partial<Location>) {
  // 与 main.tsx 同构：App.useApp() 的 message/modal 需要 antd <App> 上下文
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AntApp>
        <App />
      </AntApp>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.clearAllMocks();
  // 默认让查询成功；个别用例自行覆盖
  vi.mocked(api.getDashboard).mockResolvedValue({
    report_key: SUMMARY.report_key,
    name: SUMMARY.name,
    status: SUMMARY.status,
    visibility_scope: SUMMARY.visibility_scope,
    current_version: {
      id: 11,
      version: 2,
      note: null,
      created_by: 2,
      created_at: "2026-11-01T09:00:00",
      is_current: true,
    },
    config: CONFIG,
  });
});

describe("portal 路由守卫与主流程", () => {
  it("未登录访问首页会跳到登录页", async () => {
    renderAt("/");
    expect(await screen.findByPlaceholderText("请输入账号")).toBeInTheDocument();
    expect(screen.queryByText("报表目录")).not.toBeInTheDocument();
    expect(api.listDashboards).not.toHaveBeenCalled();
  });

  it("账号密码登录成功后进入报表目录", async () => {
    renderAt("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByPlaceholderText("请输入账号"), "viewer1");
    await user.type(screen.getByLabelText("密码"), "pass1234");
    await user.click(screen.getByRole("button", { name: /^登\s*录$/ }));

    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    expect(localStorage.getItem(TOKEN_KEY)).toBe("tok-viewer1");
    expect(api.login).toHaveBeenCalledWith("viewer1", "pass1234");
  });

  it("登录后回到被拦截前的页面", async () => {
    renderAt({ pathname: "/login", state: { from: "/dashboards/sales_overview" } });
    const user = userEvent.setup();
    await user.type(await screen.findByPlaceholderText("请输入账号"), "viewer1");
    await user.type(screen.getByLabelText("密码"), "pass1234");
    await user.click(screen.getByRole("button", { name: /^登\s*录$/ }));

    expect(await screen.findByTitle("index.html", {}, { timeout: 8000 })).toBeInTheDocument();
  });

  it("会话过期被踢回登录页时提示重新登录", async () => {
    sessionStorage.setItem("vibe-bi.session-expired", "1");
    renderAt("/login");
    expect(await screen.findByText("登录已过期，请重新登录")).toBeInTheDocument();
  });

  it("报表页以 sandbox iframe 托管当前版本 HTML 资产", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/dashboards/sales_overview");

    const frame = (await screen.findByTitle("index.html")) as HTMLIFrameElement;
    expect(frame.tagName).toBe("IFRAME");
    expect(frame.getAttribute("sandbox")).toBe(
      "allow-scripts allow-popups allow-popups-to-escape-sandbox",
    );
    expect(frame.srcdoc).toContain("window.vibeQuery");
    expect(frame.srcdoc).toContain("q_kpi");
    // 平台内报表跳转走独立约定，不把外链和跳转混在一起
    expect(frame.srcdoc).toContain("window.vibeOpenReport");
    expect(frame.srcdoc).toContain("open-report");
    // 导出按钮已注入报表（悬停可见），宿主容器挂 vibe-report-host 类供全屏/悬停显隐样式命中
    expect(frame.srcdoc).toContain("vibe-export-btn");
    expect(frame.closest(".vibe-report-host")).not.toBeNull();
  });

  it("报表页顶栏默认收起，移入顶部触发区展开、离开延迟收起，点把手可固定", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    const { container } = renderAt("/dashboards/sales_overview");
    await screen.findByTitle("index.html", {}, { timeout: 8000 });

    const header = container.querySelector("header.ant-layout-header") as HTMLElement;
    expect(header.style.transform).toBe("translateY(-100%)");

    const handle = screen.getByRole("button", { name: "展开并固定顶栏" });
    fireEvent.mouseEnter(handle.parentElement as HTMLElement);
    expect(header.style.transform).toBe("translateY(0)");

    fireEvent.mouseLeave(header);
    await waitFor(() => expect(header.style.transform).toBe("translateY(-100%)"), {
      timeout: 2000,
    });

    fireEvent.mouseEnter(header);
    fireEvent.click(screen.getByRole("button", { name: "固定顶栏" }));
    expect(localStorage.getItem("vibe-bi.reportHeaderPinned")).toBe("1");
    expect(header.style.transform).toBe("");
    expect(screen.queryByRole("button", { name: "展开并固定顶栏" })).toBeNull();
  }, 30000);

  it("报表页不再出现发布按钮，上线只在目录卡片菜单里", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/dashboards/sales_overview");

    expect(await screen.findByTitle("index.html", {}, { timeout: 10000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "发布上线" })).toBeNull();
    expect(screen.queryByRole("button", { name: "发布" })).toBeNull();
  }, 30000);

  it("顶部导航「报表目录」始终回到目录列表，看板右缘有回列表的目录键", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/dashboards/sales_overview");
    // 高负载下 iframe/目录渲染可能超过默认 1s，统一放宽查找超时
    await screen.findByTitle("index.html", {}, { timeout: 8000 });

    // 看板右缘工具键：回报表目录列表
    fireEvent.click(await screen.findByRole("button", { name: "返回报表目录" }, { timeout: 8000 }));
    expect(await screen.findByText("销售月度概览", {}, { timeout: 8000 })).toBeInTheDocument();

    // 再进报表，点顶部「报表目录」同样回列表，不再跳回上次看的报表
    fireEvent.click(await screen.findByText("销售月度概览", {}, { timeout: 8000 }));
    await screen.findByTitle("index.html", {}, { timeout: 8000 });
    fireEvent.click(await screen.findByRole("menuitem", { name: "报表目录" }, { timeout: 8000 }));
    expect(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 8000 }),
    ).toBeInTheDocument();
  }, 90000);

  it("iframe 通过 window.vibeQuery 桥接请求，父窗口用会话调 /api/query 回传", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/dashboards/sales_overview");

    const frame = (await screen.findByTitle("index.html")) as HTMLIFrameElement;
    const postSpy = vi.spyOn(frame.contentWindow!, "postMessage");
    window.dispatchEvent(
      new MessageEvent("message", {
        source: frame.contentWindow as Window,
        data: {
          source: "vibe-bridge",
          type: "query",
          id: "q1",
          queryId: "q_kpi",
          params: { month: "2026-10" },
        },
      }),
    );

    await waitFor(() =>
      expect(api.query).toHaveBeenCalledWith("sales_overview", "q_kpi", { month: "2026-10" }),
    );
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        expect.objectContaining({ type: "vibe:query-result", id: "q1", ok: true }),
        "*",
      ),
    );
  });

  it("报表内平台跳转经桥接由门户路由到目标报表，沿用当前登录会话", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/dashboards/sales_overview");

    const frame = (await screen.findByTitle("index.html")) as HTMLIFrameElement;
    window.dispatchEvent(
      new MessageEvent("message", {
        source: frame.contentWindow as Window,
        data: { source: "vibe-bridge", type: "open-report", reportKey: "sales_detail" },
      }),
    );

    await waitFor(() => expect(api.getAsset).toHaveBeenCalledWith("sales_detail"));
    // 没有把访客送去登录页：沿用主报表的会话
    expect(screen.queryByPlaceholderText("请输入账号")).toBeNull();
  });

  it("manifest 配了 insights 时桥接注入点评能力，经父窗口代理 /api/insight 回传结果", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.getAsset).mockResolvedValueOnce({
      report_key: "sales_overview",
      entry: "index.html",
      html: ASSET_HTML,
      manifest: {
        ...MANIFEST,
        insights: { query: "q_kpi", description: "total_amt 为示例销售额合计", title: "经营点评" },
      },
    });
    renderAt("/dashboards/sales_overview");

    const frame = (await screen.findByTitle("index.html")) as HTMLIFrameElement;
    expect(frame.srcdoc).toContain("window.vibeInsight");
    expect(frame.srcdoc).toContain('"title":"经营点评"');
    const postSpy = vi.spyOn(frame.contentWindow!, "postMessage");
    window.dispatchEvent(
      new MessageEvent("message", {
        source: frame.contentWindow as Window,
        data: { source: "vibe-bridge", type: "insight", id: "i1", params: { month: "2026-10" } },
      }),
    );

    await waitFor(() =>
      expect(api.insight).toHaveBeenCalledWith("sales_overview", { month: "2026-10" }),
    );
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          type: "vibe:insight-result",
          id: "i1",
          ok: true,
          text: "示例点评：D001 合计 120，本期无异常。",
          model: "qwen2.5:7b",
        }),
        "*",
      ),
    );
  }, 20000);

  it("报表内导出请求经 postMessage 走后端 CSV 导出端点", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    Object.defineProperty(window.URL, "createObjectURL", {
      value: vi.fn(() => "blob:mock"),
      configurable: true,
    });
    Object.defineProperty(window.URL, "revokeObjectURL", {
      value: vi.fn(),
      configurable: true,
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);

    renderAt("/dashboards/sales_overview");
    const frame = (await screen.findByTitle("index.html")) as HTMLIFrameElement;
    // 导出按钮已下沉到报表内图表卡片（悬停可见），点击后由 iframe 发导出消息给父窗口，
    // params 为该查询最近一次取数参数（当前页面筛选状态）
    window.dispatchEvent(
      new MessageEvent("message", {
        source: frame.contentWindow as Window,
        data: {
          source: "vibe-bridge",
          type: "export",
          queryId: "q_kpi",
          params: { month: "2026-10" },
        },
      }),
    );

    await waitFor(() =>
      expect(api.exportCsv).toHaveBeenCalledWith("sales_overview", "q_kpi", {
        month: "2026-10",
      }),
    );
    clickSpy.mockRestore();
  }, 20000);

  it("无权限报表展示 403 页", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.getAsset).mockRejectedValueOnce(new ApiError(403, "无权查看该报表"));
    renderAt("/dashboards/sales_overview");

    expect(
      await screen.findByText("你没有该报表的查看权限，如需开通请联系报表管理员。"),
    ).toBeInTheDocument();
  });

  it("admin 看到平台管理菜单，viewer 看不到", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    const adminView = renderAt("/");
    expect(await screen.findByText("平台管理")).toBeInTheDocument();
    adminView.unmount();

    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");
    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    expect(screen.queryByText("平台管理")).not.toBeInTheDocument();
  });

  it("作者本人在卡片右上角菜单里删除（归档）报表", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");

    // 弹层在 jsdom 里定位在屏外，用 fireEvent 避开 userEvent 的指针位置检查；
    // 高负载下目录卡片渲染可能超过默认 1s，统一放宽查找超时
    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: /删\s*除/ }));
    fireEvent.click(
      await screen.findByRole("button", { name: /确\s*认\s*删\s*除/ }, { timeout: 10000 }),
    );

    await waitFor(
      () => expect(api.updateStatus).toHaveBeenCalledWith("sales_overview", "archived"),
      { timeout: 10000 },
    );
  }, 90000);

  it("已上线报表的菜单里可以下线", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");

    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: /下\s*线/ }));

    await waitFor(
      () => expect(api.updateStatus).toHaveBeenCalledWith("sales_overview", "offline"),
      { timeout: 10000 },
    );
  }, 90000);

  it("历史版本弹窗里可以把旧版本回滚覆盖线上内容", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");

    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: /历\s*史\s*版\s*本/ }));

    // 弹窗先列出两个历史版本（v2 在线，v1 可回滚）
    expect(await screen.findByText("init")).toBeInTheDocument();
    expect(screen.getByText("改标题")).toBeInTheDocument();

    fireEvent.click(
      await screen.findByRole("button", { name: "回滚到此版本" }, { timeout: 10000 }),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: /确\s*认\s*回\s*滚/ }, { timeout: 10000 }),
    );

    await waitFor(() => expect(api.rollback).toHaveBeenCalledWith("sales_overview", 10), {
      timeout: 10000,
    });
  }, 120000);

  it("作者在更多操作里生成分享链接（免登录只读，给帆软挂外部链接）", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");

    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: /生成分享链接/ }));
    fireEvent.click(await screen.findByRole("button", { name: /生成链接/ }, { timeout: 10000 }));

    await waitFor(() => expect(api.saveShare).toHaveBeenCalledWith("sales_overview", 720), {
      timeout: 10000,
    });
    const input = (await screen.findByLabelText(
      "分享链接地址",
      {},
      { timeout: 8000 },
    )) as HTMLInputElement;
    expect(input.value).toContain("/s/share-token-1");
  }, 120000);

  it("已生成过链接时，弹窗直接显示原链接、累计访问，并可调有效期或撤销", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.currentShare).mockResolvedValueOnce({
      token: "share-token-1",
      mode: "link",
      expires_at: "2026-12-30T09:00:00",
      view_count: 3,
      url: null,
    });
    renderAt("/");

    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: /生成分享链接/ }));

    const input = (await screen.findByLabelText(
      "分享链接地址",
      {},
      { timeout: 8000 },
    )) as HTMLInputElement;
    expect(input.value).toContain("/s/share-token-1");
    expect(screen.getByText("累计访问 3 次")).toBeInTheDocument();
    // 有链接就不再给「生成」，只给复制、改有效期与撤销
    expect(screen.queryByRole("button", { name: /生成链接/ })).toBeNull();

    fireEvent.click(await screen.findByRole("button", { name: /更新有效期/ }));
    await waitFor(() => expect(api.saveShare).toHaveBeenCalledWith("sales_overview", 720), {
      timeout: 8000,
    });

    fireEvent.click(await screen.findByRole("button", { name: /撤销链接/ }));
    fireEvent.click(await screen.findByRole("button", { name: /确认撤销/ }, { timeout: 5000 }));
    await waitFor(() => expect(api.revokeShare).toHaveBeenCalledWith("sales_overview"), {
      timeout: 8000,
    });
  }, 60000);

  it("分享页 /s/:token 免登录渲染，取数走 shareQuery 而不是登录态接口", async () => {
    renderAt("/s/share-token-1");

    const frame = (await screen.findByTitle(
      "index.html",
      {},
      { timeout: 8000 },
    )) as HTMLIFrameElement;
    expect(frame.srcdoc).toContain("window.vibeQuery");
    // 分享页不注入 insights 配置，桥接不会出现 AI 点评按钮
    expect(frame.srcdoc).toContain("var INSIGHT = null;");
    // 不需要登录：没有跳去登录页，也不拉用户画像
    expect(screen.queryByPlaceholderText("请输入账号")).toBeNull();
    expect(api.me).not.toHaveBeenCalled();

    // 分享页的监听在拿到报表后才注册，这里等 effect 生效后再派发桥接消息
    await waitFor(
      () => {
        window.dispatchEvent(
          new MessageEvent("message", {
            source: frame.contentWindow as Window,
            data: { source: "vibe-bridge", type: "query", id: "q1", queryId: "q_kpi", params: {} },
          }),
        );
        expect(api.shareQuery).toHaveBeenCalledWith("share-token-1", "sales_overview", "q_kpi", {});
      },
      { timeout: 8000 },
    );
  }, 120000);

  it("分享页里的平台内报表跳转要求访客先登录，登录后回跳目标报表", async () => {
    renderAt("/s/share-token-1");

    const frame = (await screen.findByTitle(
      "index.html",
      {},
      { timeout: 8000 },
    )) as HTMLIFrameElement;

    // 分享页的监听在拿到报表后才注册，这里等 effect 生效后再派发桥接消息
    await waitFor(
      () => {
        window.dispatchEvent(
          new MessageEvent("message", {
            source: frame.contentWindow as Window,
            data: { source: "vibe-bridge", type: "open-report", reportKey: "sales_detail" },
          }),
        );
        expect(screen.getByPlaceholderText("请输入账号")).toBeInTheDocument();
      },
      { timeout: 8000 },
    );

    // 登录成功后回到被拦截的目标报表，而不是停在目录页
    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText("请输入账号"), "viewer1");
    await user.type(screen.getByLabelText("密码"), "pass1234");
    await user.click(screen.getByRole("button", { name: /^登\s*录$/ }));

    await waitFor(() => expect(api.getAsset).toHaveBeenCalledWith("sales_detail"), {
      timeout: 8000,
    });
  }, 120000);

  it("非作者本人的普通用户看不到报表操作菜单", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer2");
    vi.mocked(api.me).mockResolvedValue({
      id: 3,
      name: "viewer2",
      external_id: "viewer2",
      department: null,
      roles: ["viewer"],
      attributes: {},
    });
    renderAt("/");
    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "销售月度概览 操作" })).toBeNull();
    expect(screen.queryByText("草稿")).toBeNull();
    expect(screen.getByText("已上线")).toBeInTheDocument();
  }, 20000);

  it("目录卡片显示负责人与更新时间，业务用户看不到内部标识，并可搜索", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");

    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    expect(screen.getByText(/示例负责人/)).toBeInTheDocument();
    // 服务端裸时间按 UTC 解释、页面转本地时区展示；用同一个格式化函数算期望值，避免跟着运行机器时区变
    expect(
      screen.getAllByText(new RegExp(formatRelative("2026-12-01T09:30:00"))).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText(/sales_overview/)).toBeNull();

    fireEvent.change(screen.getByPlaceholderText("搜索报表名称"), {
      target: { value: "不存在" },
    });
    expect(screen.queryByText("销售月度概览")).toBeNull();
    expect(screen.getByText("没有匹配「不存在」的报表")).toBeInTheDocument();
  }, 20000);

  it("业务用户可以点星标收藏，并切到「我的收藏」只看已收藏报表", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");

    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    const star = screen.getByRole("button", { name: "收藏 销售月度概览" });
    fireEvent.click(star);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "取消收藏 销售月度概览" })).toBeInTheDocument(),
    );
    expect(api.favoriteReport).toHaveBeenCalledWith("sales_overview");
    // 点星标不触发卡片跳转
    expect(screen.getByText("销售月度概览")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /我的收藏/ }));
    expect(screen.getByText("销售月度概览")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "取消收藏 销售月度概览" }));
    await waitFor(() => expect(screen.getByText("还没有收藏的报表")).toBeInTheDocument());
    expect(api.unfavoriteReport).toHaveBeenCalledWith("sales_overview");
  }, 20000);

  it("收藏请求失败时提示错误且星标不变", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.favoriteReport).mockRejectedValueOnce(new Error("boom"));
    renderAt("/");

    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "收藏 销售月度概览" }));
    await waitFor(() => expect(screen.getByText("收藏失败，请稍后重试")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "收藏 销售月度概览" })).toBeInTheDocument();
  }, 20000);

  it("viewer 看不到访问令牌菜单", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/");
    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "访问令牌" })).toBeNull();
  }, 20000);

  it("viewer 直接打开访问令牌页会跳到 403", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    renderAt("/tokens");
    expect(await screen.findByText("403")).toBeInTheDocument();
  }, 20000);

  it("令牌页不显示已撤销令牌，也没有令牌前缀列", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    renderAt("/tokens");

    expect(await screen.findByText("笔记本")).toBeInTheDocument();
    expect(screen.queryByText("旧笔记本")).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "令牌" })).toBeNull();
  }, 20000);

  const adminProfile = {
    id: 1,
    name: "示例管理员",
    external_id: "dev-admin",
    department: null,
    roles: ["admin"],
    attributes: {},
  };

  it("管理页属性表单一起改账号/姓名/部门，其他属性保留", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([
      {
        id: 9,
        name: "旧名字",
        external_id: "mock:u9",
        department: "旧部门",
        status: "active",
        roles: ["viewer"],
        attributes: { employee_id: "EMP009", org_code: "ORG01" },
      },
    ]);
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /属\s*性/ }, { timeout: 15000 }));
    const nameInput = await screen.findByRole("textbox", { name: "姓名" }, { timeout: 5000 });
    fireEvent.change(nameInput, { target: { value: "新名字" } });
    fireEvent.change(await screen.findByLabelText("账号"), { target: { value: "EMP010" } });
    fireEvent.click(await screen.findByRole("button", { name: /保\s*存/ }));

    await waitFor(() =>
      expect(api.adminUpdateUser).toHaveBeenCalledWith(9, {
        name: "新名字",
        department: "旧部门",
        employee_id: "EMP010",
      }),
    );
    await waitFor(() =>
      expect(api.adminUpdateAttributes).toHaveBeenCalledWith(9, {
        employee_id: "EMP010",
        org_code: "ORG01",
        data_domains: "ALL",
      }),
    );
  }, 60000);

  it("管理页属性弹窗按已有数据权限回填，可全选", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([
      {
        id: 9,
        name: "示例用户",
        external_id: "mock:u9",
        department: null,
        status: "active",
        roles: ["developer"],
        attributes: { employee_id: "EMP009", data_domains: "FIN" },
      },
    ]);
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /属\s*性/ }, { timeout: 15000 }));
    expect(await screen.findByText("FIN", {}, { timeout: 5000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "全选" }));
    fireEvent.click(await screen.findByRole("button", { name: /保\s*存/ }));

    await waitFor(() =>
      expect(api.adminUpdateAttributes).toHaveBeenCalledWith(
        9,
        expect.objectContaining({ data_domains: "ALL" }),
      ),
    );
  }, 60000);

  it("管理页数据资产页签展示标签并支持同步表清单", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([]);
    vi.mocked(api.adminDataAssets).mockResolvedValue({
      items: [
        {
          id: 1,
          datasource: "doris",
          database: "ads",
          table: "example_fin",
          comment: "财务示例表",
          tags: ["FIN", "核心指标"],
          active: true,
          synced_at: null,
        },
      ],
      total: 1,
    });
    vi.mocked(api.adminSyncDataAssets).mockResolvedValue({
      total: 1,
      added: 1,
      updated: 0,
      inactive: 0,
    });
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /数据与模型/ }, { timeout: 15000 }));
    fireEvent.click(await screen.findByRole("button", { name: "数据资产" }));
    expect(await screen.findByText("先选择标签，再查看对应的数据表")).toBeInTheDocument();
    expect(screen.queryByText("example_fin")).not.toBeInTheDocument();

    fireEvent.click(await screen.findByText("核心指标", {}, { timeout: 10000 }));
    expect(await screen.findByText("example_fin", {}, { timeout: 10000 })).toBeInTheDocument();
    expect(screen.getByText("FIN")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /同步表清单/ }));
    await waitFor(() => expect(api.adminSyncDataAssets).toHaveBeenCalled());
  }, 60000);

  it("管理页数据连接页签展示连接、新建并测试连接", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /数据与模型/ }, { timeout: 15000 }));
    fireEvent.click(await screen.findByRole("button", { name: "数据连接" }));
    expect(await screen.findByText("127.0.0.1:9030", {}, { timeout: 10000 })).toBeInTheDocument();
    expect(screen.getByText("doris")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /新建连接/ }));
    fireEvent.change(await screen.findByRole("textbox", { name: "连接名" }), {
      target: { value: "ora_new" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: "主机地址" }), {
      target: { value: "10.0.0.8" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: "数据库名" }), {
      target: { value: "dw2" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: "用户名" }), {
      target: { value: "readonly" },
    });
    fireEvent.click(screen.getByRole("button", { name: /测试连通/ }));
    await waitFor(() =>
      expect(api.adminProbeConnection).toHaveBeenCalledWith(
        expect.objectContaining({
          connection_id: undefined,
          type: "doris",
          host: "10.0.0.8",
          database: "dw2",
          username: "readonly",
          port: 9030,
        }),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: /保\s*存/ }));

    await waitFor(() =>
      expect(api.adminCreateConnection).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "ora_new",
          type: "doris",
          host: "10.0.0.8",
          database: "dw2",
          username: "readonly",
          port: 9030,
          enabled: true,
        }),
      ),
    );

    fireEvent.click(await screen.findByRole("button", { name: /测\s*试/ }));
    await waitFor(() => expect(api.adminTestConnection).toHaveBeenCalledWith(1));
  }, 90000);

  it("管理页 AI 模型页签展示模型、新建并测试连通", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /数据与模型/ }, { timeout: 15000 }));
    fireEvent.click(await screen.findByRole("button", { name: "AI 模型" }));
    expect(await screen.findByText("local_qwen", {}, { timeout: 10000 })).toBeInTheDocument();
    expect(screen.getByText("http://127.0.0.1:11434/v1")).toBeInTheDocument();
    expect(screen.getByText("qwen2.5:7b")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /新建模型/ }));
    fireEvent.change(await screen.findByRole("textbox", { name: "名称" }), {
      target: { value: "vllm_main" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: "接口地址" }), {
      target: { value: "http://127.0.0.1:8000/v1" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: "模型名" }), {
      target: { value: "qwen2.5:14b" },
    });
    fireEvent.click(screen.getByRole("button", { name: /测试连通/ }));
    await waitFor(() =>
      expect(api.adminProbeAiModel).toHaveBeenCalledWith(
        expect.objectContaining({
          base_url: "http://127.0.0.1:8000/v1",
          model: "qwen2.5:14b",
        }),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: /保\s*存/ }));
    await waitFor(() =>
      expect(api.adminCreateAiModel).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "vllm_main",
          base_url: "http://127.0.0.1:8000/v1",
          model: "qwen2.5:14b",
          enabled: true,
          is_default: false,
        }),
      ),
    );

    fireEvent.click(await screen.findByRole("button", { name: /测\s*试/ }));
    await waitFor(() => expect(api.adminTestAiModel).toHaveBeenCalledWith(1));
  }, 90000);

  it("管理页性能管理页签设置默认超时与报表单独超时", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminPerformance).mockResolvedValue({
      default_query_timeout_seconds: 60,
      min_query_timeout_seconds: 1,
      max_query_timeout_seconds: 3600,
      reports: [
        {
          report_key: "sales_overview",
          name: "销售月度概览",
          status: "active",
          query_timeout_seconds: null,
        },
      ],
    });
    vi.mocked(api.adminUpdateDefaultTimeout).mockResolvedValue({
      default_query_timeout_seconds: 90,
    });
    vi.mocked(api.adminUpdateReportTimeout).mockResolvedValue({
      report_key: "sales_overview",
      name: "销售月度概览",
      status: "active",
      query_timeout_seconds: 180,
    });
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /运行与审计/ }, { timeout: 15000 }));
    fireEvent.click(await screen.findByRole("button", { name: "性能管理" }));
    expect(await screen.findByText("销售月度概览", {}, { timeout: 10000 })).toBeInTheDocument();
    expect(screen.getByText("跟随默认（60 秒）")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("默认查询超时"), { target: { value: "90" } });
    fireEvent.click(screen.getByRole("button", { name: /保存默认值/ }));
    await waitFor(() => expect(api.adminUpdateDefaultTimeout).toHaveBeenCalledWith(90));

    fireEvent.click(screen.getByRole("button", { name: /^设\s*置$/ }));
    fireEvent.change(await screen.findByLabelText("报表查询超时"), { target: { value: "180" } });
    fireEvent.click(await screen.findByRole("button", { name: /^保\s*存$/ }));
    await waitFor(() =>
      expect(api.adminUpdateReportTimeout).toHaveBeenCalledWith("sales_overview", 180),
    );
  }, 60000);

  it("管理页删除账号要先过二次确认", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([
      {
        id: 9,
        name: "待删账号",
        external_id: "mock:u9",
        department: null,
        status: "active",
        roles: ["viewer"],
      },
    ]);
    renderAt("/admin");

    fireEvent.click(
      await screen.findByRole("button", { name: "待删账号 更多操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: "删除用户" }, { timeout: 5000 }));
    expect(api.adminDeleteUser).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "确认删除" }, { timeout: 5000 }));

    await waitFor(() => expect(api.adminDeleteUser).toHaveBeenCalledWith(9));
  }, 60000);

  it("管理页新建用户提交账号与角色", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([]);
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /新建用户/ }, { timeout: 15000 }));
    fireEvent.change(await screen.findByLabelText("初始密码"), {
      target: { value: "init-pass-123" },
    });
    fireEvent.change(await screen.findByLabelText("账号"), { target: { value: "EMP001" } });
    fireEvent.click(await screen.findByRole("button", { name: /创\s*建/ }));

    await waitFor(() =>
      expect(api.adminCreateUser).toHaveBeenCalledWith(
        expect.objectContaining({
          role: "viewer",
          employee_id: "EMP001",
        }),
      ),
    );
  }, 60000);

  it("管理页从企微导入全员先过二次确认并展示结果", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([]);
    vi.mocked(api.adminImportWecomUsers).mockResolvedValue({
      members: 12,
      created: 9,
      skipped: 3,
      dry_run: false,
    });
    renderAt("/admin");

    fireEvent.click(
      await screen.findByRole("button", { name: /从企微导入全员/ }, { timeout: 15000 }),
    );
    expect(api.adminImportWecomUsers).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "开始导入" }, { timeout: 5000 }));

    await waitFor(() => expect(api.adminImportWecomUsers).toHaveBeenCalled());
    expect(await screen.findByText(/新增 9，已存在跳过 3/)).toBeTruthy();
  }, 60000);

  it("管理页用户列表可按账号搜索过滤", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([
      {
        id: 1,
        name: "示例用户甲",
        external_id: "mock:EMP001",
        department: "示例部门",
        status: "active",
        roles: ["viewer"],
        attributes: { employee_id: "EMP001" },
      },
      {
        id: 2,
        name: "示例用户乙",
        external_id: "mock:EMP002",
        department: "示例部门",
        status: "active",
        roles: ["viewer"],
        attributes: { employee_id: "EMP002" },
      },
    ]);
    renderAt("/admin");

    expect(await screen.findByText("示例用户甲", undefined, { timeout: 15000 })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("搜索用户"), { target: { value: "EMP002" } });

    await waitFor(() => expect(screen.queryByText("示例用户甲")).toBeNull());
    expect(screen.getByText("示例用户乙")).toBeTruthy();
  }, 60000);

  it("审计日志页按条件查询并展示统计汇总", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([
      {
        id: 9,
        name: "示例用户",
        external_id: "mock:EMP009",
        department: "示例部门",
        status: "active",
        roles: ["viewer"],
        attributes: {},
      },
    ]);
    vi.mocked(api.adminAudit).mockResolvedValue({
      items: [
        {
          id: 1,
          user_id: 9,
          action: "dashboard.update_status",
          target: "sales_overview",
          detail: "status=active",
          created_at: "2026-12-01T09:30:00",
        },
      ],
      total: 1,
    });
    vi.mocked(api.adminAuditStats).mockResolvedValue({
      total: 1,
      by_category: [{ category: "report", count: 1 }],
      top_actions: [{ action: "dashboard.update_status", count: 1 }],
      top_dev_actions: [{ action: "dev.query", count: 3 }],
      top_reports: [{ report_key: "sales_overview", name: "销售月度概览", count: 4 }],
      by_user: [{ user_id: 9, name: "示例用户", count: 1 }],
      by_day: [{ date: "2026-12-01", count: 1 }],
      usage_by_day: [{ date: "2026-12-01", opens: 4, dev: 3 }],
      kpis: {
        active_reports: { value: 1, previous: 0 },
        report_opens: { value: 4, previous: 2 },
        report_queries: { value: 6, previous: null },
        active_users: { value: 1, previous: 1 },
        login_failures: { value: 0, previous: 1 },
        online_users: { value: 2, previous: null },
        daily_avg_visits: { value: 1.3, previous: 0.7 },
      },
    });
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /运行与审计/ }, { timeout: 15000 }));
    fireEvent.click(await screen.findByRole("button", { name: "审计日志" }));
    expect(
      (await screen.findAllByText(/dashboard\.update_status/, undefined, { timeout: 5000 })).length,
    ).toBeGreaterThan(0);
    await waitFor(() =>
      expect(api.adminAudit).toHaveBeenCalledWith(
        expect.objectContaining({ limit: 20, offset: 0 }),
      ),
    );
    const firstQuery = vi.mocked(api.adminAudit).mock.calls[0]?.[0];
    expect(typeof firstQuery?.start).toBe("string");
    expect(screen.getByRole("button", { name: /报表\s*1/ })).toBeInTheDocument();
    expect(screen.getByText("示例用户")).toBeInTheDocument();
    expect(screen.getByText("活跃用户数")).toBeInTheDocument();
    expect(screen.getByText("活跃报表数")).toBeInTheDocument();
    expect(screen.getByText("日均访问量")).toBeInTheDocument();
    expect(screen.getByText("在线人数")).toBeInTheDocument();
    expect(screen.queryByText("登录失败 / 异常")).toBeNull();
    expect(screen.queryByText("Top 排行")).toBeNull();
    expect(screen.queryByText("按天趋势")).toBeNull();

    Object.defineProperty(window.URL, "createObjectURL", {
      value: vi.fn(() => "blob:mock"),
      configurable: true,
    });
    Object.defineProperty(window.URL, "revokeObjectURL", {
      value: vi.fn(),
      configurable: true,
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    fireEvent.click(screen.getByRole("button", { name: "导出 CSV" }));
    await waitFor(() => expect(api.adminAuditExport).toHaveBeenCalled());
    const exportFilters = vi.mocked(api.adminAuditExport).mock.calls[0]?.[0];
    expect(exportFilters?.start).toBe(firstQuery?.start);
    expect(exportFilters).not.toHaveProperty("limit");
    expect(clickSpy).toHaveBeenCalled();
    clickSpy.mockRestore();

    fireEvent.click(screen.getByRole("button", { name: "查看" }));
    expect(await screen.findByRole("button", { name: "复制详情" })).toBeInTheDocument();
    expect(await screen.findByText("可一键复制")).toBeInTheDocument();
  }, 90000);

  it("报表使用页只展示访问统计与明细，点选报表可下钻", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminUsers).mockResolvedValue([
      {
        id: 9,
        name: "示例用户",
        external_id: "mock:EMP009",
        department: "示例部门",
        status: "active",
        roles: ["viewer"],
        attributes: {},
      },
    ]);
    vi.mocked(api.adminUsageOverview).mockResolvedValue({
      kpis: {
        active_reports: { value: 2, previous: 1 },
        report_opens: { value: 8, previous: 4 },
        open_users: { value: 3, previous: 2 },
        report_queries: { value: 6, previous: null },
      },
      by_day: [{ date: "2026-12-01", opens: 5, queries: 3 }],
      reports: [
        { report_key: "sales_overview", name: "销售月度概览", opens: 5, users: 2, queries: 4 },
        { report_key: "stock_detail", name: "示例库存报表", opens: 2, users: 1, queries: 1 },
      ],
    });
    vi.mocked(api.adminUsageEvents).mockResolvedValue({
      items: [
        {
          id: 1,
          report_key: "sales_overview",
          report_name: "销售月度概览",
          user_id: 9,
          source: "portal",
          created_at: "2026-12-01T09:30:00",
        },
        {
          id: 2,
          report_key: "sales_overview",
          report_name: "销售月度概览",
          user_id: null,
          source: "share",
          created_at: "2026-12-01T08:00:00",
        },
      ],
      total: 2,
    });
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: /运行与审计/ }, { timeout: 15000 }));
    fireEvent.click(await screen.findByRole("button", { name: "报表使用" }));
    await waitFor(() => expect(api.adminUsageEvents).toHaveBeenCalled());
    expect(api.adminAudit).not.toHaveBeenCalled();
    expect(typeof vi.mocked(api.adminUsageOverview).mock.calls[0]?.[0]?.start).toBe("string");

    expect(await screen.findByText("报表访问量", undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText("访问人数")).toBeInTheDocument();
    expect(screen.getByText("报表查询量")).toBeInTheDocument();
    expect(screen.getByText("匿名访客")).toBeInTheDocument();
    expect(screen.getByText("分享链接")).toBeInTheDocument();
    expect(screen.getByText("示例用户")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /销售月度概览/ }));
    await waitFor(() =>
      expect(api.adminUsageOverview).toHaveBeenCalledWith(
        expect.objectContaining({ report_key: "sales_overview" }),
      ),
    );
    expect(api.adminUsageEvents).toHaveBeenCalledWith(
      expect.objectContaining({ report_key: "sales_overview", limit: 20, offset: 0 }),
    );
  }, 90000);

  it("已下线报表的菜单里点上线会调用状态接口", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.listDashboards).mockResolvedValueOnce([
      {
        report_key: "sales_overview",
        name: "销售月度概览",
        status: "offline",
        owner_id: 2,
        owner_name: "示例负责人",
        visibility_scope: "all",
        current_version: 1,
        updated_at: "2026-12-01T09:30:00",
      },
    ]);
    renderAt("/");

    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: /上\s*线/ }));

    await waitFor(() => expect(api.updateStatus).toHaveBeenCalledWith("sales_overview", "active"), {
      timeout: 10000,
    });
  }, 90000);

  it("卡片菜单的可见范围弹窗可回显并保存默认配置", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.listDashboards).mockResolvedValueOnce([
      {
        report_key: "sales_overview",
        name: "销售月度概览",
        status: "active",
        owner_id: 2,
        owner_name: "示例负责人",
        visibility_scope: "restricted",
        visibility_count: 0,
        current_version: 1,
        updated_at: "2026-12-01T09:30:00",
      },
    ]);
    vi.mocked(api.getVisibility).mockResolvedValueOnce({
      scope: "restricted",
      targets: [],
      users: [],
    });
    renderAt("/");

    expect(await screen.findByText("仅开发者和管理员")).toBeInTheDocument();
    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: "可见范围" }));

    await waitFor(() => expect(api.getVisibility).toHaveBeenCalledWith("sales_overview"));
    expect(await screen.findByText("仅开发者和管理员（默认）")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /仅开发者和管理员（默认）/ })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: /保\s*存/ }));

    await waitFor(() =>
      expect(api.updateVisibility).toHaveBeenCalledWith("sales_overview", "restricted", []),
    );
  }, 90000);

  it("可见范围选指定用户时可搜索并保存用户 id", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.getVisibility).mockResolvedValueOnce({
      scope: "restricted",
      targets: [],
      users: [],
    });
    vi.mocked(api.searchUsers).mockResolvedValue([
      { id: 9, name: "示例用户", employee_id: "EMP001", department: "示例部门" },
    ]);
    renderAt("/");

    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("menuitem", { name: "可见范围" }));
    await waitFor(() => expect(api.getVisibility).toHaveBeenCalledWith("sales_overview"));

    fireEvent.click(await screen.findByRole("radio", { name: "指定用户或用户组" }));
    await waitFor(() => expect(api.searchUsers).toHaveBeenCalled());
    fireEvent.mouseDown(screen.getByRole("combobox", { name: "指定用户" }));
    fireEvent.click(await screen.findByText("示例用户（EMP001） · 示例部门"));
    fireEvent.click(screen.getByRole("button", { name: /保\s*存/ }));

    await waitFor(() =>
      expect(api.updateVisibility).toHaveBeenCalledWith("sales_overview", "users", ["9"]),
    );
  }, 90000);

  it("管理页可见范围页签显示范围摘要并回显指定用户", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.listDashboards).mockResolvedValueOnce([
      {
        report_key: "sales_overview",
        name: "销售月度概览",
        status: "active",
        owner_id: 2,
        owner_name: "示例负责人",
        visibility_scope: "restricted",
        visibility_count: 2,
        current_version: 1,
        updated_at: "2026-12-01T09:30:00",
      },
    ]);
    vi.mocked(api.getVisibility).mockResolvedValueOnce({
      scope: "users",
      targets: ["9"],
      users: [{ id: 9, name: "示例用户", employee_id: "EMP001", department: "示例部门" }],
    });
    renderAt("/admin");

    fireEvent.click(
      await screen.findByRole("button", { name: "报表可见范围" }, { timeout: 15000 }),
    );
    expect(await screen.findByText("指定 2 人")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /配\s*置/ }));

    await waitFor(() => expect(api.getVisibility).toHaveBeenCalledWith("sales_overview"));
    expect(await screen.findByText("示例用户（EMP001） · 示例部门")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "指定用户或用户组" })).toBeChecked();
  }, 60000);

  it("可见范围可选用户组、回显组名并按 group 目标保存", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.listDashboards).mockResolvedValueOnce([
      {
        report_key: "sales_overview",
        name: "销售月度概览",
        status: "active",
        owner_id: 2,
        owner_name: "示例负责人",
        visibility_scope: "restricted",
        visibility_count: 3,
        current_version: 1,
        updated_at: "2026-12-01T09:30:00",
      },
    ]);
    vi.mocked(api.listGroups).mockResolvedValueOnce([
      { id: 5, name: "示例用户组", member_count: 3 },
    ]);
    vi.mocked(api.getVisibility).mockResolvedValueOnce({
      scope: "users",
      targets: ["group:5"],
      users: [],
    });
    renderAt("/admin");

    fireEvent.click(
      await screen.findByRole("button", { name: "报表可见范围" }, { timeout: 15000 }),
    );
    fireEvent.click(await screen.findByRole("button", { name: /配\s*置/ }));
    await waitFor(() => expect(api.getVisibility).toHaveBeenCalledWith("sales_overview"));
    expect(await screen.findByText("示例用户组（3 人）")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /保\s*存/ }));

    await waitFor(() =>
      expect(api.updateVisibility).toHaveBeenCalledWith("sales_overview", "users", ["group:5"]),
    );
  }, 60000);

  it("管理页用户组管理页签可查看并新建用户组", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    vi.mocked(api.adminGroups).mockResolvedValueOnce([
      {
        id: 5,
        name: "示例用户组",
        member_count: 1,
        members: [{ id: 9, name: "示例用户", employee_id: "EMP001", department: "示例部门" }],
      },
    ]);
    renderAt("/admin");

    fireEvent.click(await screen.findByRole("button", { name: "用户组管理" }, { timeout: 15000 }));
    expect(await screen.findByText("示例用户组")).toBeInTheDocument();
    expect(screen.getByText("示例用户")).toBeInTheDocument();

    vi.mocked(api.searchUsers).mockResolvedValue([
      { id: 9, name: "示例用户", employee_id: "EMP001", department: "示例部门" },
    ]);
    fireEvent.click(screen.getByRole("button", { name: /新建用户组/ }));
    fireEvent.change(await screen.findByLabelText("用户组名称"), {
      target: { value: "新建组" },
    });
    await waitFor(() => expect(api.searchUsers).toHaveBeenCalled());
    fireEvent.mouseDown(screen.getByRole("combobox", { name: "用户组成员" }));
    fireEvent.click(await screen.findByText("示例用户（EMP001） · 示例部门"));
    fireEvent.click(screen.getByRole("button", { name: /创\s*建/ }));

    await waitFor(() =>
      expect(api.adminCreateGroup).toHaveBeenCalledWith({ name: "新建组", user_ids: [9] }),
    );
  }, 60000);

  it("工作台上手指引给的是远程 MCP 配置，不再要求本机 vibe-mcp", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-admin");
    vi.mocked(api.me).mockResolvedValue(adminProfile);
    renderAt("/workbench");

    expect(
      (await screen.findAllByText(/\/mcp/, undefined, { timeout: 15000 })).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText(/vibe-mcp/)).toBeNull();
    expect(screen.queryByText(/勾选工作区/)).toBeNull();
  }, 60000);

  it("工作台的报表操作与报表目录一致，可下线/删除/回滚", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.me).mockResolvedValue({
      id: 2,
      name: "viewer1",
      external_id: "viewer1",
      department: "D001",
      roles: ["developer"],
      attributes: { org_code: "D001" },
    });
    vi.mocked(api.listDashboards).mockResolvedValue([
      {
        report_key: "sales_overview",
        name: "销售月度概览",
        status: "active",
        owner_id: 2,
        owner_name: "示例负责人",
        visibility_scope: "all",
        current_version: 1,
        updated_at: "2026-12-01T09:30:00",
      },
    ]);
    renderAt("/workbench");

    fireEvent.click(
      await screen.findByRole("button", { name: "销售月度概览 操作" }, { timeout: 15000 }),
    );
    expect(screen.getByRole("menuitem", { name: /下\s*线/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /可见范围/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /生成分享链接/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /历史版本/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /转让负责人/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /删\s*除/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("menuitem", { name: /下\s*线/ }));
    await waitFor(
      () => expect(api.updateStatus).toHaveBeenCalledWith("sales_overview", "offline"),
      { timeout: 10000 },
    );
  }, 90000);

  it("没有保存版本的报表在目录里只显示「已下线」，不出现草稿和英文状态", async () => {
    localStorage.setItem(TOKEN_KEY, "tok-viewer1");
    vi.mocked(api.listDashboards).mockResolvedValueOnce([
      {
        report_key: "sales_overview",
        name: "销售月度概览",
        status: "offline",
        owner_id: 2,
        owner_name: "示例负责人",
        visibility_scope: "all",
        current_version: null,
        updated_at: null,
      },
    ]);
    renderAt("/");

    expect(await screen.findByText("销售月度概览")).toBeInTheDocument();
    expect(screen.getByText("已下线")).toBeInTheDocument();
    expect(screen.queryByText("草稿")).toBeNull();
    expect(screen.queryByText("Offline")).toBeNull();
  }, 20000);
});
