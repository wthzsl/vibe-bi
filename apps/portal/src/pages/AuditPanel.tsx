/**
 * 审计日志：先看平台使用概览（KPI + 按天趋势 + Top 排行），再筛明细。
 * 明细默认摘要展示，长 SQL/JSON 在右侧抽屉里格式化查看与复制。
 */
import { App, Button, Drawer, Input, Select, Space, Table, Tag, Tooltip } from "antd";
import type { ReactNode } from "react";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  api,
  type AdminUser,
  type AuditFilters,
  type AuditItem,
  type AuditKpiValue,
  type AuditKpis,
  type AuditStats,
  type AuditUsageDay,
  type DashboardSummary,
} from "../api";
import {
  AUDIT_CATEGORY_LABELS,
  describeAction,
  detailObject,
  extractSql,
  formatDetail,
  isDevAction,
  summarizeDetail,
  targetKind,
} from "../auditMeta";
import { copyText } from "../clipboard";
import { InfoHint } from "../components/InfoHint";
import { TimeText } from "../components/TimeText";
import { formatDateTime } from "../time";

const AUDIT_PAGE_SIZE = 20;

const AUDIT_RANGE_OPTIONS = [
  { value: 7, label: "近 7 天" },
  { value: 30, label: "近 30 天" },
  { value: 90, label: "近 90 天" },
  { value: 0, label: "全部时间" },
];

const AUDIT_CATEGORY_OPTIONS = [
  { value: "all", label: "全部类别" },
  { value: "report", label: "报表" },
  { value: "account", label: "账号与部门" },
  { value: "login", label: "登录" },
  { value: "token", label: "令牌" },
  { value: "dev", label: "开发工具" },
  { value: "other", label: "其他" },
];

interface DeltaView {
  text: string;
  tone: "good" | "bad" | "flat" | "none";
}

function deltaView(kpi: AuditKpiValue, invert = false): DeltaView {
  if (kpi.previous === null) return { text: "无对比区间", tone: "none" };
  const diff = kpi.value - kpi.previous;
  if (diff === 0) return { text: "持平", tone: "flat" };
  let amount: string;
  if (kpi.previous === 0) {
    amount = `${diff > 0 ? "新增" : "减少"} ${Math.abs(diff)}`;
  } else {
    const pct = Math.abs(diff / kpi.previous) * 100;
    amount = `${pct >= 100 ? Math.round(pct) : pct.toFixed(1)}%`;
  }
  const good = invert ? diff < 0 : diff > 0;
  return { text: `${diff > 0 ? "↑" : "↓"} ${amount}`, tone: good ? "good" : "bad" };
}

function KpiCard({
  label,
  kpi,
  hint,
  invert = false,
  footer,
}: {
  label: string;
  kpi: AuditKpiValue;
  hint: string;
  invert?: boolean;
  footer?: ReactNode;
}) {
  const delta = deltaView(kpi, invert);
  return (
    <div className="vb-kpi-card">
      <div className="vb-kpi-head">
        <span className="vb-kpi-label">{label}</span>
        <InfoHint text={hint} ariaLabel={`${label}口径说明`} />
      </div>
      <div className="vb-kpi-value">{kpi.value.toLocaleString("zh-CN")}</div>
      <div className="vb-kpi-foot">
        <span className={`vb-kpi-delta vb-kpi-delta-${delta.tone}`}>{delta.text}</span>
        {kpi.previous !== null ? (
          <span className="vb-kpi-prev">较上期 {kpi.previous.toLocaleString("zh-CN")}</span>
        ) : null}
      </div>
      {footer ? <div className="vb-kpi-sub">{footer}</div> : null}
    </div>
  );
}

function KpiRow({ kpis }: { kpis: AuditKpis }) {
  const queriesDelta = deltaView(kpis.report_queries);
  return (
    <div className="vb-kpi-grid">
      <KpiCard
        label="活跃报表数"
        kpi={kpis.active_reports}
        hint="周期内至少被打开 1 次的报表数（按报表去重），来自门户与分享链接的打开记录。"
      />
      <KpiCard
        label="报表访问 / 查询量"
        kpi={kpis.report_opens}
        hint="报表访问 = 门户与分享链接打开次数；报表查询 = 报表实际取数次数。比值为与上一等长周期对比。"
        footer={
          <span>
            查询 <strong>{kpis.report_queries.value.toLocaleString("zh-CN")}</strong> 次 ·{" "}
            {queriesDelta.text}
          </span>
        }
      />
      <KpiCard
        label="活跃用户数"
        kpi={kpis.active_users}
        hint="周期内打开过报表、执行过查询或有操作记录的去重用户数。"
      />
      <KpiCard
        label="登录失败 / 异常"
        kpi={kpis.login_failures}
        invert
        hint="周期内登录失败次数（账号密码与单点登录均计入）。上升标红，需要排查来源。"
      />
    </div>
  );
}

function buildSeries(days: AuditUsageDay[], rangeDays: number): AuditUsageDay[] {
  if (days.length === 0) return [];
  const byDate = new Map(days.map((day) => [day.date, day]));
  const today = new Date().toISOString().slice(0, 10);
  const earliest = days[0]?.date ?? today;
  let start = earliest;
  if (rangeDays > 0) {
    const windowStart = new Date(Date.now() - rangeDays * 86_400_000).toISOString().slice(0, 10);
    start = windowStart < earliest ? windowStart : earliest;
  }
  const latest = days[days.length - 1]?.date ?? today;
  const end = latest > today ? latest : today;
  const series: AuditUsageDay[] = [];
  const cursor = new Date(`${start}T00:00:00Z`);
  const last = new Date(`${end}T00:00:00Z`);
  let guard = 0;
  while (cursor <= last && guard < 400) {
    const key = cursor.toISOString().slice(0, 10);
    series.push(byDate.get(key) ?? { date: key, opens: 0, dev: 0 });
    cursor.setUTCDate(cursor.getUTCDate() + 1);
    guard += 1;
  }
  return series;
}

function niceMax(value: number): number {
  if (value <= 4) return Math.max(1, value);
  const magnitude = 10 ** Math.floor(Math.log10(value));
  const scaled = value / magnitude;
  const step = scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return step * magnitude;
}

function UsageTrend({ days, rangeDays }: { days: AuditUsageDay[]; rangeDays: number }) {
  const series = useMemo(() => buildSeries(days, rangeDays), [days, rangeDays]);
  const max = Math.max(1, ...series.map((day) => day.opens + day.dev));
  const axisMax = niceMax(max);
  const totalOpens = series.reduce((sum, day) => sum + day.opens, 0);
  const totalDev = series.reduce((sum, day) => sum + day.dev, 0);

  return (
    <div className="vb-audit-card vb-trend-card">
      <div className="vb-card-head">
        <div>
          <div className="vb-card-title">按天趋势</div>
          <div className="vb-card-sub">业务看数（报表访问）对比研发调试</div>
        </div>
        <div className="vb-trend-legend">
          <span className="vb-trend-legend-item">
            <i className="vb-trend-swatch vb-trend-swatch-open" aria-hidden="true" />
            报表访问 {totalOpens.toLocaleString("zh-CN")}
          </span>
          <span className="vb-trend-legend-item">
            <i className="vb-trend-swatch vb-trend-swatch-dev" aria-hidden="true" />
            开发调试 {totalDev.toLocaleString("zh-CN")}
          </span>
        </div>
      </div>
      {series.length === 0 ? (
        <div className="vb-trend-empty">当前时间范围内暂无使用记录</div>
      ) : (
        <div className="vb-trend">
          <div className="vb-trend-axis" aria-hidden="true">
            <span>{axisMax}</span>
            <span>{Math.round(axisMax / 2)}</span>
            <span>0</span>
          </div>
          <div className="vb-trend-main">
            <div className="vb-trend-bars">
              {series.map((day) => {
                const total = day.opens + day.dev;
                return (
                  <Tooltip
                    key={day.date}
                    trigger={["hover", "focus"]}
                    title={
                      <div className="vb-trend-tooltip">
                        <div className="vb-trend-tooltip-date">{day.date}</div>
                        <div>报表访问 {day.opens} 次</div>
                        <div>开发调试 {day.dev} 次</div>
                      </div>
                    }
                  >
                    <div
                      className="vb-trend-col"
                      tabIndex={0}
                      aria-label={`${day.date}：报表访问 ${day.opens} 次，开发调试 ${day.dev} 次`}
                    >
                      <div
                        className="vb-trend-stack"
                        style={{ height: `${(total / axisMax) * 100}%` }}
                      >
                        {day.opens > 0 ? (
                          <span
                            className="vb-trend-seg vb-trend-seg-open"
                            style={{ flexGrow: day.opens }}
                          />
                        ) : null}
                        {day.dev > 0 ? (
                          <span
                            className="vb-trend-seg vb-trend-seg-dev"
                            style={{ flexGrow: day.dev }}
                          />
                        ) : null}
                      </div>
                    </div>
                  </Tooltip>
                );
              })}
            </div>
            <div className="vb-trend-xaxis" aria-hidden="true">
              <span>{series[0]?.date.slice(5)}</span>
              <span>{series[Math.floor(series.length / 2)]?.date.slice(5)}</span>
              <span>{series[series.length - 1]?.date.slice(5)}</span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

interface RankItem {
  key: string;
  label: string;
  title?: string;
  count: number;
  active: boolean;
  onSelect: () => void;
}

function RankList({ items }: { items: RankItem[] }) {
  const max = Math.max(1, ...items.map((item) => item.count));
  return (
    <div className="vb-rank-list">
      {items.map((item) => (
        <button
          key={item.key}
          type="button"
          className={`vb-rank-item${item.active ? " vb-rank-item-active" : ""}`}
          title={item.title}
          aria-pressed={item.active}
          onClick={item.onSelect}
        >
          <span className="vb-rank-label">{item.label}</span>
          <span className="vb-rank-track" aria-hidden="true">
            <span className="vb-rank-bar" style={{ width: `${(item.count / max) * 100}%` }} />
          </span>
          <span className="vb-rank-count">{item.count}</span>
        </button>
      ))}
    </div>
  );
}

function RankToggle({ open, label, onClick }: { open: boolean; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      className="vb-rank-toggle"
      aria-expanded={open}
      onClick={onClick}
    >
      <svg
        className={`vb-admin-group-caret${open ? " vb-admin-group-caret-open" : ""}`}
        width="10"
        height="10"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <polyline points="9 6 15 12 9 18" />
      </svg>
      {label}
    </button>
  );
}

function RankingCard({
  stats,
  action,
  onAction,
  userId,
  onUser,
  target,
  onTarget,
}: {
  stats: AuditStats;
  action: string | undefined;
  onAction: (action: string | undefined) => void;
  userId: number | undefined;
  onUser: (userId: number | undefined) => void;
  target: string | undefined;
  onTarget: (target: string | undefined) => void;
}) {
  const [showDev, setShowDev] = useState(false);
  const devActions = (stats.top_dev_actions ?? []).filter((item) => isDevAction(item.action));
  const actions = stats.top_actions.slice(0, 6);
  const users = stats.by_user.slice(0, 6);
  const reports = (stats.top_reports ?? []).slice(0, 5);

  return (
    <div className="vb-audit-card vb-rank-card">
      <div className="vb-card-head">
        <div>
          <div className="vb-card-title">Top 排行</div>
          <div className="vb-card-sub">点击任一条目可筛选下方明细</div>
        </div>
      </div>
      <div className="vb-rank-section">
        <div className="vb-rank-head">动作</div>
        {actions.length === 0 ? (
          <div className="vb-rank-empty">暂无</div>
        ) : (
          <RankList
            items={actions.map((item) => ({
              key: item.action,
              label: describeAction(item.action).label,
              title: item.action,
              count: item.count,
              active: action === item.action,
              onSelect: () => onAction(action === item.action ? undefined : item.action),
            }))}
          />
        )}
        {devActions.length > 0 ? (
          <>
            <RankToggle
              open={showDev}
              label={`开发调试动作 ${devActions.length}`}
              onClick={() => setShowDev((value) => !value)}
            />
            {showDev ? (
              <RankList
                items={devActions.map((item) => ({
                  key: item.action,
                  label: describeAction(item.action).label,
                  title: item.action,
                  count: item.count,
                  active: action === item.action,
                  onSelect: () => onAction(action === item.action ? undefined : item.action),
                }))}
              />
            ) : null}
          </>
        ) : null}
      </div>
      <div className="vb-rank-section">
        <div className="vb-rank-head">操作人</div>
        {users.length === 0 ? (
          <div className="vb-rank-empty">暂无</div>
        ) : (
          <RankList
            items={users.map((item) => ({
              key: item.user_id === null ? "system" : String(item.user_id),
              label: item.name,
              count: item.count,
              active: item.user_id !== null && userId === item.user_id,
              onSelect: () => {
                if (item.user_id === null) return;
                onUser(userId === item.user_id ? undefined : item.user_id);
              },
            }))}
          />
        )}
      </div>
      {reports.length > 0 ? (
        <div className="vb-rank-section">
          <div className="vb-rank-head">报表访问</div>
          <RankList
            items={reports.map((item) => ({
              key: item.report_key,
              label: item.name,
              title: item.report_key,
              count: item.count,
              active: target === item.report_key,
              onSelect: () => onTarget(target === item.report_key ? undefined : item.report_key),
            }))}
          />
        </div>
      ) : null}
    </div>
  );
}

interface TargetView {
  kind: string | null;
  name: string;
  sub?: string;
}

function findUserByTarget(target: string, users: AdminUser[]): AdminUser | undefined {
  const direct = users.find((user) => user.external_id === target);
  if (direct) return direct;
  const stripped = target.replace(/^(?:mock|wecom):/, "");
  return users.find((user) => user.external_id === stripped || user.external_id.endsWith(`:${stripped}`));
}

function describeTarget(
  row: AuditItem,
  dashboards: Map<string, DashboardSummary>,
  users: AdminUser[],
): TargetView {
  const target = row.target ?? "";
  const kind = targetKind(row.action);
  if (!target) return { kind, name: "—" };
  if (row.action === "dev.query") return { kind, name: "在线 SQL 试跑" };
  if (row.action === "user.import_wecom") return { kind, name: "企业微信通讯录" };
  if (row.action === "department.sync") return { kind, name: "部门列表" };
  if (
    row.action.startsWith("dashboard.") ||
    row.action.startsWith("asset.") ||
    row.action === "ai_insight.generate" ||
    row.action === "workspace.write_file"
  ) {
    const dashboard = dashboards.get(target);
    return dashboard
      ? { kind, name: dashboard.name, sub: target }
      : { kind, name: target };
  }
  if (row.action === "performance.update_default") return { kind, name: "全局默认查询超时" };
  if (row.action === "performance.update_report_timeout") {
    const dashboard = dashboards.get(target);
    return dashboard ? { kind, name: dashboard.name, sub: target } : { kind, name: target };
  }
  if (row.action.startsWith("user.") && /^\d+$/.test(target)) {
    const user = users.find((item) => String(item.id) === target);
    return user
      ? { kind, name: user.name, sub: `#${target}` }
      : { kind, name: `用户 #${target}` };
  }
  if (row.action.startsWith("user.") || row.action.startsWith("login")) {
    const user = findUserByTarget(target, users);
    return user ? { kind, name: user.name, sub: target } : { kind, name: target };
  }
  if (row.action.startsWith("group.") && /^\d+$/.test(target)) {
    const nameField = detailObject(row.detail)?.name;
    const name = typeof nameField === "string" ? nameField : row.action === "group.delete" ? row.detail : null;
    return name
      ? { kind, name: `用户组：${name}`, sub: `#${target}` }
      : { kind, name: `用户组 #${target}` };
  }
  if (row.action.startsWith("token.") && /^\d+$/.test(target)) {
    const nameMatch = /name=([^,\s]+)/.exec(row.detail ?? "");
    return { kind, name: nameMatch ? `令牌：${nameMatch[1]}` : `令牌 #${target}`, sub: `#${target}` };
  }
  return { kind, name: target };
}

function RiskTag({ label, risk }: { label: string; risk: "danger" | "warning" | null }) {
  if (!risk) return <span className="vb-audit-action-label">{label}</span>;
  return (
    <Tag className="vb-audit-risk" color={risk === "danger" ? "error" : "warning"} bordered={false}>
      {label}
    </Tag>
  );
}

function highlightJson(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /("(?:[^"\\]|\\.)*")(\s*:)?|(-?\b\d+(?:\.\d+)?\b)|\b(true|false|null)\b/g;
  let last = 0;
  let index = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    if (match[1] !== undefined) {
      const isKey = match[2] !== undefined;
      nodes.push(
        <span key={index++} className={isKey ? "vb-json-key" : "vb-json-string"}>
          {match[1]}
        </span>,
      );
      if (match[2]) nodes.push(match[2]);
    } else if (match[3] !== undefined) {
      nodes.push(
        <span key={index++} className="vb-json-number">
          {match[3]}
        </span>,
      );
    } else if (match[4] !== undefined) {
      nodes.push(
        <span key={index++} className="vb-json-bool">
          {match[4]}
        </span>,
      );
    }
    last = pattern.lastIndex;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

const SQL_KEYWORDS =
  "select|from|where|join|left|right|inner|outer|on|and|or|not|in|is|null|as|group|by|order|having|limit|offset|union|all|distinct|case|when|then|else|end|like|between|insert|update|delete|with|desc|asc";

function highlightSql(sql: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = new RegExp(
    `(--[^\\n]*|'(?:[^']|'')*')|\\b(${SQL_KEYWORDS})\\b|\\b(\\d+(?:\\.\\d+)?)\\b`,
    "gi",
  );
  let last = 0;
  let index = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(sql)) !== null) {
    if (match.index > last) nodes.push(sql.slice(last, match.index));
    if (match[1] !== undefined) {
      nodes.push(
        <span key={index++} className="vb-sql-string">
          {match[1]}
        </span>,
      );
    } else if (match[2] !== undefined) {
      nodes.push(
        <span key={index++} className="vb-sql-keyword">
          {match[2]}
        </span>,
      );
    } else if (match[3] !== undefined) {
      nodes.push(
        <span key={index++} className="vb-sql-number">
          {match[3]}
        </span>,
      );
    }
    last = pattern.lastIndex;
  }
  if (last < sql.length) nodes.push(sql.slice(last));
  return nodes;
}

function AuditDetailDrawer({
  row,
  users,
  dashboards,
  onClose,
}: {
  row: AuditItem | null;
  users: AdminUser[];
  dashboards: Map<string, DashboardSummary>;
  onClose: () => void;
}) {
  const { message } = App.useApp();
  const meta = row ? describeAction(row.action, row.detail) : null;
  const target = row ? describeTarget(row, dashboards, users) : null;
  const operator = row
    ? row.user_id === null
      ? "系统"
      : `${users.find((user) => user.id === row.user_id)?.name ?? "已删除账号"}（#${row.user_id}）`
    : "";
  const formattedAll = row ? formatDetail(row.detail) : { kind: "text" as const, text: "" };
  const sql = row ? extractSql(row.detail) : null;
  const detailObj = row ? detailObject(row.detail) : null;
  const restObj =
    detailObj && sql !== null
      ? Object.fromEntries(Object.entries(detailObj).filter(([key]) => key !== "sql"))
      : null;
  const restText = restObj ? JSON.stringify(restObj, null, 2) : "";
  const formatted =
    restObj && Object.keys(restObj).length > 0
      ? { kind: "json" as const, text: restText }
      : formattedAll;
  const showDetail = sql !== null ? restText !== "" : formattedAll.text !== "";

  const copy = async (text: string, label: string) => {
    const ok = await copyText(text);
    if (ok) message.success(`${label}已复制`);
    else message.error("复制失败，请手动选择文本复制");
  };

  return (
    <Drawer
      open={row !== null}
      onClose={onClose}
      width={560}
      title={
        row && meta ? (
          <span className="vb-drawer-title">
            <span>{meta.label}</span>
            <span className="vb-drawer-title-code">{row.action}</span>
          </span>
        ) : (
          "审计详情"
        )
      }
      extra={
        row && row.detail ? (
          <Button size="small" onClick={() => void copy(row.detail ?? "", "详情")}>
            复制详情
          </Button>
        ) : null
      }
    >
      {row && meta && target ? (
        <div className="vb-drawer-body">
          <dl className="vb-drawer-meta">
            <dt>时间</dt>
            <dd>{formatDateTime(row.created_at)}</dd>
            <dt>操作人</dt>
            <dd>{operator}</dd>
            <dt>动作</dt>
            <dd>
              <span>{meta.label}</span>
              <span className="vb-drawer-code">{row.action}</span>
            </dd>
            <dt>对象</dt>
            <dd>
              {target.kind ? <span className="vb-audit-target-kind">{target.kind}</span> : null}
              <span>{target.name}</span>
              {target.sub ? <span className="vb-drawer-code">{target.sub}</span> : null}
            </dd>
            <dt>类别</dt>
            <dd>{AUDIT_CATEGORY_LABELS[categoryOf(row.action)] ?? "其他"}</dd>
          </dl>
          {!row.detail || (!showDetail && sql === null) ? (
            <div className="vb-detail-empty">该记录没有附加详情</div>
          ) : (
            <>
              {sql !== null ? (
                <div className="vb-detail-block">
                  <div className="vb-detail-head">
                    <span>SQL</span>
                    <Button size="small" onClick={() => void copy(sql, "SQL")}>
                      复制 SQL
                    </Button>
                  </div>
                  <pre className="vb-detail-code">{highlightSql(sql)}</pre>
                </div>
              ) : null}
              {showDetail ? (
                <div className="vb-detail-block">
                  <div className="vb-detail-head">
                    <span>{formatted.kind === "json" ? "JSON" : "详情"}</span>
                    {sql !== null ? null : <span className="vb-detail-head-hint">可一键复制</span>}
                  </div>
                  <pre className="vb-detail-code">
                    {formatted.kind === "json" ? highlightJson(formatted.text) : formatted.text}
                  </pre>
                </div>
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </Drawer>
  );
}

function categoryOf(action: string): string {
  if (action.startsWith("dashboard.") || action.startsWith("asset.")) return "report";
  if (action.startsWith("user.") || action.startsWith("department.") || action.startsWith("group."))
    return "account";
  if (action.startsWith("login")) return "login";
  if (action.startsWith("token.")) return "token";
  if (isDevAction(action)) return "dev";
  return "other";
}

export function AuditPanel() {
  const { message } = App.useApp();
  const [rows, setRows] = useState<AuditItem[]>([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState<AuditStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [dashboards, setDashboards] = useState<DashboardSummary[]>([]);
  const [rangeDays, setRangeDays] = useState(30);
  const [category, setCategory] = useState("all");
  const [action, setAction] = useState<string | undefined>(undefined);
  const [target, setTarget] = useState<string | undefined>(undefined);
  const [userId, setUserId] = useState<number | undefined>(undefined);
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const [exporting, setExporting] = useState(false);
  const [detailRow, setDetailRow] = useState<AuditItem | null>(null);
  const [detailOpen, setDetailOpen] = useState(true);

  const filters = useMemo<AuditFilters>(() => {
    const next: AuditFilters = {};
    if (rangeDays > 0) {
      next.start = new Date(Date.now() - rangeDays * 24 * 60 * 60 * 1000).toISOString();
    }
    if (category !== "all") next.category = category;
    if (action) next.action = action;
    if (target) next.target = target;
    if (userId !== undefined) next.user_id = userId;
    if (keyword) next.q = keyword;
    return next;
  }, [rangeDays, category, action, target, userId, keyword]);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const [listed, nextStats] = await Promise.all([
        api.adminAudit({
          ...filters,
          limit: AUDIT_PAGE_SIZE,
          offset: (page - 1) * AUDIT_PAGE_SIZE,
        }),
        api.adminAuditStats(filters),
      ]);
      setRows(listed.items);
      setTotal(listed.total);
      setStats(nextStats);
    } catch {
      message.error("审计日志加载失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, [filters, page, message]);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    void api
      .adminUsers()
      .then(setUsers)
      .catch(() => undefined);
    void api
      .listDashboards()
      .then(setDashboards)
      .catch(() => undefined);
  }, []);

  const usersById = useMemo(() => new Map(users.map((user) => [user.id, user])), [users]);
  const dashboardsByKey = useMemo(
    () => new Map(dashboards.map((item) => [item.report_key, item])),
    [dashboards],
  );

  const exportCsv = async () => {
    setExporting(true);
    try {
      const blob = await api.adminAuditExport(filters);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `audit_logs_${new Date().toISOString().slice(0, 10)}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      message.error("审计日志导出失败，请稍后重试");
    } finally {
      setExporting(false);
    }
  };

  const applyCategory = (next: string) => {
    setCategory(next);
    setPage(1);
  };
  const applyAction = (next: string | undefined) => {
    setAction(next);
    setPage(1);
  };
  const applyTarget = (next: string | undefined) => {
    setTarget(next);
    setPage(1);
  };
  const applyUser = (next: number | undefined) => {
    setUserId(next);
    setPage(1);
  };

  const categoryCounts = stats?.by_category ?? [];
  const allCategoryCount = categoryCounts.reduce((sum, item) => sum + item.count, 0);
  const categories = categoryCounts.filter((item) => item.count > 0);
  const targetView =
    target === undefined
      ? null
      : { name: dashboardsByKey.get(target)?.name ?? target, key: target };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <div className="vb-audit-toolbar">
        <Space wrap size={8} align="center">
          <Select<number>
            size="small"
            value={rangeDays}
            onChange={(value) => {
              setRangeDays(value);
              setPage(1);
            }}
            options={AUDIT_RANGE_OPTIONS}
            style={{ width: 110 }}
            aria-label="时间范围"
          />
          <Select<string>
            size="small"
            value={category}
            onChange={applyCategory}
            options={AUDIT_CATEGORY_OPTIONS}
            style={{ width: 128 }}
            aria-label="动作类别"
          />
          <Select<number>
            size="small"
            value={userId}
            onChange={applyUser}
            options={users.map((user) => ({
              value: user.id,
              label: `${user.name}（${user.external_id}）`,
            }))}
            allowClear
            placeholder="全部操作人"
            style={{ width: 180 }}
            aria-label="操作人"
          />
          <Input.Search
            size="small"
            allowClear
            value={keywordInput}
            placeholder="搜索动作 / 对象 / 详情"
            aria-label="搜索审计日志"
            style={{ width: 220 }}
            onChange={(event) => {
              setKeywordInput(event.target.value);
              if (!event.target.value) {
                setKeyword("");
                setPage(1);
              }
            }}
            onSearch={(value) => {
              setKeyword(value.trim());
              setPage(1);
            }}
          />
          {action ? (
            <Tag
              closable
              className="vb-filter-tag"
              onClose={(event) => {
                event.preventDefault();
                applyAction(undefined);
              }}
            >
              动作：{describeAction(action).label}
            </Tag>
          ) : null}
          {targetView ? (
            <Tag
              closable
              className="vb-filter-tag"
              onClose={(event) => {
                event.preventDefault();
                applyTarget(undefined);
              }}
            >
              对象：{targetView.name}
            </Tag>
          ) : null}
        </Space>
        <Space size={10} align="center">
          <span className="vb-panel-count">共 {total} 条记录</span>
          <Button
            size="small"
            onClick={() => void exportCsv()}
            loading={exporting}
            disabled={loading || total === 0}
          >
            导出 CSV
          </Button>
        </Space>
      </div>

      {stats?.kpis ? <KpiRow kpis={stats.kpis} /> : null}

      {stats ? (
        <div className="vb-cat-chips" role="group" aria-label="按类别筛选">
          <button
            type="button"
            className={`vb-cat-chip${category === "all" ? " vb-cat-chip-active" : ""}`}
            aria-pressed={category === "all"}
            onClick={() => applyCategory("all")}
          >
            全部 <span className="vb-cat-count">{allCategoryCount}</span>
          </button>
          {categories.map((item) => {
            const active = category === item.category;
            return (
              <button
                key={item.category}
                type="button"
                className={`vb-cat-chip${active ? " vb-cat-chip-active" : ""}`}
                aria-pressed={active}
                onClick={() => applyCategory(active ? "all" : item.category)}
              >
                {AUDIT_CATEGORY_LABELS[item.category] ?? item.category}{" "}
                <span className="vb-cat-count">{item.count}</span>
              </button>
            );
          })}
        </div>
      ) : null}

      {stats ? (
        <div className="vb-audit-overview">
          <UsageTrend days={stats.usage_by_day ?? []} rangeDays={rangeDays} />
          <RankingCard
            stats={stats}
            action={action}
            onAction={applyAction}
            userId={userId}
            onUser={applyUser}
            target={target}
            onTarget={applyTarget}
          />
        </div>
      ) : null}

      <div className="vb-audit-section">
        <div className="vb-audit-section-head">
          <div className="vb-card-head-left">
            <button
              type="button"
              className="vb-audit-collapse"
              aria-expanded={detailOpen}
              onClick={() => setDetailOpen((value) => !value)}
            >
              <svg
                className={`vb-admin-group-caret${detailOpen ? " vb-admin-group-caret-open" : ""}`}
                width="10"
                height="10"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <polyline points="9 6 15 12 9 18" />
              </svg>
              审计明细
            </button>
            <InfoHint
              text="列表默认展示摘要，点击任意行或「查看」在右侧抽屉格式化查看完整 SQL / JSON；操作人显示姓名与账号 ID。"
              ariaLabel="审计明细说明"
            />
          </div>
          <span className="vb-panel-count">
            {keyword || action || target || userId !== undefined || category !== "all"
              ? "已按筛选条件过滤"
              : "全部记录"}
          </span>
        </div>
        {detailOpen ? (
          <Table<AuditItem>
            rowKey="id"
            size="small"
            loading={loading}
            dataSource={rows}
            onRow={(row) => ({
              onClick: () => setDetailRow(row),
            })}
            rowClassName="vb-audit-row"
            pagination={{
              current: page,
              pageSize: AUDIT_PAGE_SIZE,
              total,
              showSizeChanger: false,
              onChange: setPage,
            }}
            locale={{ emptyText: "当前筛选条件下没有审计记录" }}
            columns={[
              {
                title: "时间",
                dataIndex: "created_at",
                width: 150,
                render: (value: string | null) => <TimeText value={value} />,
              },
              {
                title: "动作",
                dataIndex: "action",
                width: 180,
                render: (value: string, row) => {
                  const meta = describeAction(value, row.detail);
                  return (
                    <div className="vb-audit-action">
                      <RiskTag label={meta.label} risk={meta.risk} />
                      <span className="vb-audit-action-code">{value}</span>
                    </div>
                  );
                },
              },
              {
                title: "对象",
                dataIndex: "target",
                width: 220,
                render: (_: unknown, row) => {
                  const view = describeTarget(row, dashboardsByKey, users);
                  return (
                    <div className="vb-audit-target" title={view.sub ?? view.name}>
                      {view.kind ? <span className="vb-audit-target-kind">{view.kind}</span> : null}
                      <span className="vb-audit-target-text">
                        <span className="vb-audit-target-name">{view.name}</span>
                        {view.sub ? (
                          <span className="vb-audit-target-sub">{view.sub}</span>
                        ) : null}
                      </span>
                    </div>
                  );
                },
              },
              {
                title: "操作人",
                dataIndex: "user_id",
                width: 150,
                render: (value: number | null) => {
                  if (value === null) return <span className="vb-cell-muted">系统</span>;
                  const user = usersById.get(value);
                  if (!user) {
                    return (
                      <span className="vb-audit-op">
                        <span className="vb-audit-op-name vb-cell-muted">已删除账号</span>
                        <span className="vb-audit-op-id">#{value}</span>
                      </span>
                    );
                  }
                  const extra = [user.external_id && `账号 ${user.external_id}`, user.department]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <Tooltip title={extra || user.name}>
                      <span className="vb-audit-op">
                        <span className="vb-audit-op-name">{user.name}</span>
                        <span className="vb-audit-op-id">#{value}</span>
                      </span>
                    </Tooltip>
                  );
                },
              },
              {
                title: "摘要",
                dataIndex: "detail",
                render: (_: unknown, row) => {
                  const summary = summarizeDetail(row.action, row.detail);
                  return (
                    <span className="vb-audit-summary" title={summary}>
                      {summary || <span className="vb-cell-muted">—</span>}
                    </span>
                  );
                },
              },
              {
                title: "",
                key: "open",
                width: 64,
                render: (_: unknown, row) => (
                  <Button
                    type="link"
                    size="small"
                    onClick={(event) => {
                      event.stopPropagation();
                      setDetailRow(row);
                    }}
                  >
                    查看
                  </Button>
                ),
              },
            ]}
          />
        ) : null}
      </div>

      <AuditDetailDrawer
        row={detailRow}
        users={users}
        dashboards={dashboardsByKey}
        onClose={() => setDetailRow(null)}
      />
    </Space>
  );
}
