/**
 * 报表使用：只看报表访问统计与访问明细（门户打开 / 分享链接），
 * 不含保存、生成、撤销等操作类审计记录。
 */
import { App, Select, Space, Table, Tooltip } from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  api,
  type AdminUser,
  type AuditKpiValue,
  type DashboardSummary,
  type UsageDay,
  type UsageEventItem,
  type UsageFilters,
  type UsageKpis,
  type UsageOverview,
} from "../api";
import { InfoHint } from "../components/InfoHint";
import { TimeText } from "../components/TimeText";

const USAGE_PAGE_SIZE = 20;

const USAGE_RANGE_OPTIONS = [
  { value: 7, label: "近 7 天" },
  { value: 30, label: "近 30 天" },
  { value: 90, label: "近 90 天" },
  { value: 0, label: "全部时间" },
];

interface DeltaView {
  text: string;
  tone: "good" | "bad" | "flat" | "none";
}

function deltaView(kpi: AuditKpiValue): DeltaView {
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
  return { text: `${diff > 0 ? "↑" : "↓"} ${amount}`, tone: diff > 0 ? "good" : "bad" };
}

function KpiCard({
  label,
  kpi,
  hint,
}: {
  label: string;
  kpi: AuditKpiValue;
  hint: string;
}) {
  const delta = deltaView(kpi);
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
    </div>
  );
}

function KpiRow({ kpis }: { kpis: UsageKpis }) {
  return (
    <div className="vb-kpi-grid">
      <KpiCard
        label="报表访问量"
        kpi={kpis.report_opens}
        hint="周期内通过门户或分享链接打开报表的次数，不含保存、生成、撤销等操作。"
      />
      <KpiCard
        label="访问人数"
        kpi={kpis.open_users}
        hint="周期内打开过报表的去重登录用户数；分享链接的匿名访问不计入人数。"
      />
      <KpiCard
        label="报表查询量"
        kpi={kpis.report_queries}
        hint="报表打开后实际执行取数的次数，反映数据库查询压力。"
      />
      <KpiCard
        label="活跃报表数"
        kpi={kpis.active_reports}
        hint="周期内至少被打开 1 次的报表数量（按报表去重）。"
      />
    </div>
  );
}

function buildSeries(days: UsageDay[], rangeDays: number): UsageDay[] {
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
  const series: UsageDay[] = [];
  const cursor = new Date(`${start}T00:00:00Z`);
  const last = new Date(`${end}T00:00:00Z`);
  let guard = 0;
  while (cursor <= last && guard < 400) {
    const key = cursor.toISOString().slice(0, 10);
    series.push(byDate.get(key) ?? { date: key, opens: 0, queries: 0 });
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

function UsageTrend({ days, rangeDays }: { days: UsageDay[]; rangeDays: number }) {
  const series = useMemo(() => buildSeries(days, rangeDays), [days, rangeDays]);
  const max = Math.max(1, ...series.map((day) => day.opens + day.queries));
  const axisMax = niceMax(max);
  const totalOpens = series.reduce((sum, day) => sum + day.opens, 0);
  const totalQueries = series.reduce((sum, day) => sum + day.queries, 0);

  return (
    <div className="vb-audit-card vb-trend-card">
      <div className="vb-card-head">
        <div>
          <div className="vb-card-title">按天趋势</div>
          <div className="vb-card-sub">报表访问对比实际查询</div>
        </div>
        <div className="vb-trend-legend">
          <span className="vb-trend-legend-item">
            <i className="vb-trend-swatch vb-trend-swatch-open" aria-hidden="true" />
            报表访问 {totalOpens.toLocaleString("zh-CN")}
          </span>
          <span className="vb-trend-legend-item">
            <i className="vb-trend-swatch vb-trend-swatch-query" aria-hidden="true" />
            报表查询 {totalQueries.toLocaleString("zh-CN")}
          </span>
        </div>
      </div>
      {series.length === 0 ? (
        <div className="vb-trend-empty">当前时间范围内暂无报表访问记录</div>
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
                const total = day.opens + day.queries;
                return (
                  <Tooltip
                    key={day.date}
                    trigger={["hover", "focus"]}
                    title={
                      <div className="vb-trend-tooltip">
                        <div className="vb-trend-tooltip-date">{day.date}</div>
                        <div>报表访问 {day.opens} 次</div>
                        <div>报表查询 {day.queries} 次</div>
                      </div>
                    }
                  >
                    <div
                      className="vb-trend-col"
                      tabIndex={0}
                      aria-label={`${day.date}：报表访问 ${day.opens} 次，报表查询 ${day.queries} 次`}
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
                        {day.queries > 0 ? (
                          <span
                            className="vb-trend-seg vb-trend-seg-query"
                            style={{ flexGrow: day.queries }}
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

function ReportRankCard({
  reports,
  reportKey,
  onSelect,
}: {
  reports: UsageOverview["reports"];
  reportKey: string | undefined;
  onSelect: (key: string | undefined) => void;
}) {
  const max = Math.max(1, ...reports.map((item) => item.opens));
  return (
    <div className="vb-audit-card vb-rank-card">
      <div className="vb-card-head">
        <div>
          <div className="vb-card-title">报表访问排行</div>
          <div className="vb-card-sub">按访问次数排序，点击某报表只看它的数据</div>
        </div>
      </div>
      {reports.length === 0 ? (
        <div className="vb-rank-empty">当前时间范围内暂无报表访问</div>
      ) : (
        <div className="vb-rank-list">
          {reports.slice(0, 8).map((item) => {
            const active = reportKey === item.report_key;
            const rank: RankItem = {
              key: item.report_key,
              label: item.name,
              title: `${item.name}（${item.report_key}）：访问 ${item.opens} 次 · 查询 ${item.queries} 次 · ${item.users} 人`,
              count: item.opens,
              active,
              onSelect: () => onSelect(active ? undefined : item.report_key),
            };
            return (
              <button
                key={rank.key}
                type="button"
                className={`vb-rank-item${rank.active ? " vb-rank-item-active" : ""}`}
                title={rank.title}
                aria-pressed={rank.active}
                onClick={rank.onSelect}
              >
                <span className="vb-rank-label">{rank.label}</span>
                <span className="vb-rank-track" aria-hidden="true">
                  <span
                    className="vb-rank-bar"
                    style={{ width: `${(rank.count / max) * 100}%` }}
                  />
                </span>
                <span className="vb-rank-count">{rank.count}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

function sourceLabel(source: string): string {
  if (source === "share") return "分享链接";
  if (source === "portal") return "门户";
  return source;
}

export function UsagePanel() {
  const { message } = App.useApp();
  const [overview, setOverview] = useState<UsageOverview | null>(null);
  const [rows, setRows] = useState<UsageEventItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [dashboards, setDashboards] = useState<DashboardSummary[]>([]);
  const [rangeDays, setRangeDays] = useState(30);
  const [reportKey, setReportKey] = useState<string | undefined>(undefined);
  const [page, setPage] = useState(1);

  const filters = useMemo<UsageFilters>(() => {
    const next: UsageFilters = {};
    if (rangeDays > 0) {
      next.start = new Date(Date.now() - rangeDays * 24 * 60 * 60 * 1000).toISOString();
    }
    if (reportKey) next.report_key = reportKey;
    return next;
  }, [rangeDays, reportKey]);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const [nextOverview, listed] = await Promise.all([
        api.adminUsageOverview(filters),
        api.adminUsageEvents({
          ...filters,
          limit: USAGE_PAGE_SIZE,
          offset: (page - 1) * USAGE_PAGE_SIZE,
        }),
      ]);
      setOverview(nextOverview);
      setRows(listed.items);
      setTotal(listed.total);
    } catch {
      message.error("报表使用数据加载失败，请稍后重试");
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
  const reports = overview?.reports ?? [];
  const reportOptions = useMemo(() => {
    const items = reports.map((item) => ({ value: item.report_key, label: item.name }));
    if (reportKey && !items.some((item) => item.value === reportKey)) {
      const fallback = dashboards.find((item) => item.report_key === reportKey);
      items.unshift({ value: reportKey, label: fallback?.name ?? reportKey });
    }
    return items;
  }, [reports, reportKey, dashboards]);

  const selectReport = (next: string | undefined) => {
    setReportKey(next);
    setPage(1);
  };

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
            options={USAGE_RANGE_OPTIONS}
            style={{ width: 110 }}
            aria-label="时间范围"
          />
          <Select<string>
            size="small"
            value={reportKey}
            onChange={selectReport}
            options={reportOptions}
            allowClear
            showSearch
            optionFilterProp="label"
            placeholder="全部报表"
            style={{ width: 220 }}
            aria-label="筛选报表"
          />
          {reportKey ? (
            <InfoHint
              text="当前只统计所选报表；点击右侧排行里的已选报表可取消筛选。"
              ariaLabel="报表筛选说明"
            />
          ) : null}
        </Space>
        <Space size={10} align="center">
          <span className="vb-panel-count">共 {total} 次访问</span>
        </Space>
      </div>

      {overview?.kpis ? <KpiRow kpis={overview.kpis} /> : null}

      {overview ? (
        <div className="vb-audit-overview">
          <UsageTrend days={overview.by_day} rangeDays={rangeDays} />
          <ReportRankCard reports={reports} reportKey={reportKey} onSelect={selectReport} />
        </div>
      ) : null}

      <div className="vb-audit-section">
        <div className="vb-audit-section-head">
          <div className="vb-card-head-left">
            <span className="vb-card-title">访问明细</span>
            <InfoHint
              text="仅包含报表打开记录（门户访问与分享链接），不含保存、生成、撤销等操作；分享链接的匿名访问显示为「匿名访客」。"
              ariaLabel="访问明细说明"
            />
          </div>
          <span className="vb-panel-count">
            {reportKey ? "已按报表筛选" : "全部报表"}
          </span>
        </div>
        <Table<UsageEventItem>
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={rows}
          pagination={{
            current: page,
            pageSize: USAGE_PAGE_SIZE,
            total,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{ emptyText: "当前筛选条件下暂无报表访问记录" }}
          columns={[
            {
              title: "时间",
              dataIndex: "created_at",
              width: 150,
              render: (value: string | null) => <TimeText value={value} />,
            },
            {
              title: "报表",
              dataIndex: "report_name",
              render: (_: unknown, row) => (
                <div className="vb-audit-target" title={row.report_key}>
                  <span className="vb-audit-target-text">
                    <span className="vb-audit-target-name">{row.report_name}</span>
                    <span className="vb-audit-target-sub">{row.report_key}</span>
                  </span>
                </div>
              ),
            },
            {
              title: "访问人",
              dataIndex: "user_id",
              width: 190,
              render: (value: number | null) => {
                if (value === null) return <span className="vb-cell-muted">匿名访客</span>;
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
              title: "来源",
              dataIndex: "source",
              width: 120,
              render: (value: string) => (
                <span className="vb-audit-target-kind">{sourceLabel(value)}</span>
              ),
            },
          ]}
        />
      </div>
    </Space>
  );
}
