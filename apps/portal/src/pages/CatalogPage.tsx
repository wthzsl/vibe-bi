/**
 * 报表目录：只列当前用户可见且未删除的报表（viewer 只见已上线版本，已下线的只对开发者可见）。
 * 作者本人与 admin 在卡片右上角拿到一个「⋯」菜单：上线 / 下线 / 历史版本回滚 / 删除。
 * 状态文案只有两种：已上线 / 已下线（从未上线的保存版本也算下线）；archived 不进默认列表。
 * 工具条：数量 + 开发者状态筛选 + 排序 + 搜索同一行；卡片正文状态用圆点弱化，悬停才出现打开箭头。
 * 收藏：每张卡片右上角有星标（viewer 也可点），工具条可切到「我的收藏」只看已收藏报表。
 */
import { App, Button, Card, Input, List, Segmented, Select, Space, Typography } from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, type DashboardSummary } from "../api";
import { useAuth } from "../auth";
import { PageShell } from "../components/PageShell";
import { PageState } from "../components/PageState";
import { ReportActions } from "../components/ReportActions";
import { TimeText } from "../components/TimeText";
import { reportStatusMeta } from "../reportStatus";
import { visibilityMeta } from "../reportVisibility";
import { parseServerTime } from "../time";
import { SPACE } from "../theme/layout";

type StatusFilter = "all" | "active" | "offline";
type SortMode = "recent" | "name";

export function CatalogPage() {
  const navigate = useNavigate();
  // message 由 main.tsx 的 antd <App> 提供（与 Token 页一致）
  const { profile } = useAuth();
  const { message } = App.useApp();
  const [items, setItems] = useState<DashboardSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [keyword, setKeyword] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [sort, setSort] = useState<SortMode>("recent");
  const [onlyFavorites, setOnlyFavorites] = useState(false);

  const isAdmin = profile?.roles.includes("admin") ?? false;
  const canDevelop = isAdmin || (profile?.roles.includes("developer") ?? false);

  const load = useCallback(async () => {
    try {
      setItems(await api.listDashboards());
      setError(null);
    } catch {
      // 后端原文对业务用户没有意义，统一给人话
      setError("报表加载失败，请稍后重试");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /** 只有作者本人或 admin 能拿到这张报表的操作菜单 */
  const canManage = (item: DashboardSummary) =>
    isAdmin || (item.owner_id != null && item.owner_id === profile?.id);

  const all = useMemo(() => items ?? [], [items]);
  const favoriteCount = all.filter((item) => item.is_favorite).length;
  const onlineCount = all.filter((item) => reportStatusMeta(item).tone === "success").length;
  const offlineCount = all.length - onlineCount;

  const toggleFavorite = async (item: DashboardSummary) => {
    const next = !item.is_favorite;
    try {
      if (next) await api.favoriteReport(item.report_key);
      else await api.unfavoriteReport(item.report_key);
      setItems((prev) =>
        (prev ?? []).map((row) =>
          row.report_key === item.report_key ? { ...row, is_favorite: next } : row,
        ),
      );
    } catch {
      message.error(next ? "收藏失败，请稍后重试" : "取消收藏失败，请稍后重试");
    }
  };

  const term = keyword.trim().toLowerCase();
  const matched = all.filter(
    (item) =>
      (!onlyFavorites || item.is_favorite) &&
      (!term ||
        item.name.toLowerCase().includes(term) ||
        (canDevelop && item.report_key.toLowerCase().includes(term))),
  );
  const filtered =
    canDevelop && statusFilter !== "all"
      ? matched.filter(
          (item) =>
            (reportStatusMeta(item).tone === "success" ? "active" : "offline") === statusFilter,
        )
      : matched;
  const visibleItems = [...filtered].sort((a, b) => {
    if (sort === "name") return a.name.localeCompare(b.name, "zh-CN");
    const left = parseServerTime(a.updated_at)?.getTime() ?? 0;
    const right = parseServerTime(b.updated_at)?.getTime() ?? 0;
    return right - left;
  });

  const emptyText = term ? (
    <Space direction="vertical" size={SPACE.sm}>
      <span>没有匹配「{keyword.trim()}」的报表</span>
      <Button size="small" onClick={() => setKeyword("")}>
        清除搜索
      </Button>
    </Space>
  ) : onlyFavorites ? (
    <Space direction="vertical" size={SPACE.sm}>
      <span>还没有收藏的报表</span>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        点卡片右上角的星标，把常用报表收进这里
      </Typography.Text>
      <Button size="small" onClick={() => setOnlyFavorites(false)}>
        查看全部
      </Button>
    </Space>
  ) : statusFilter !== "all" ? (
    <Space direction="vertical" size={SPACE.sm}>
      <span>「{statusFilter === "active" ? "已上线" : "已下线"}」下没有报表</span>
      <Button size="small" onClick={() => setStatusFilter("all")}>
        查看全部
      </Button>
    </Space>
  ) : (
    <Space direction="vertical" size={SPACE.xs}>
      <span>还没有你能看的报表</span>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        需要新报表，请联系平台开发者
      </Typography.Text>
    </Space>
  );

  return (
    <PageShell>
      <Space direction="vertical" size={SPACE.lg} style={{ width: "100%" }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: SPACE.md,
            flexWrap: "wrap",
          }}
        >
          <Space size={SPACE.md} wrap>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              共 {visibleItems.length} 份
            </Typography.Text>
            {canDevelop ? (
              <Segmented
                size="small"
                value={statusFilter}
                onChange={(value) => setStatusFilter(value as StatusFilter)}
                options={[
                  { value: "all", label: `全部 ${all.length}` },
                  { value: "active", label: `已上线 ${onlineCount}` },
                  { value: "offline", label: `已下线 ${offlineCount}` },
                ]}
              />
            ) : null}
            <Button
              size="small"
              type={onlyFavorites ? "primary" : "default"}
              aria-pressed={onlyFavorites}
              onClick={() => setOnlyFavorites((value) => !value)}
            >
              我的收藏 {favoriteCount}
            </Button>
          </Space>
          <Space size={SPACE.sm} wrap>
            <Select<SortMode>
              size="small"
              value={sort}
              onChange={setSort}
              aria-label="排序方式"
              style={{ width: 108 }}
              options={[
                { value: "recent", label: "最近更新" },
                { value: "name", label: "名称排序" },
              ]}
            />
            <Input.Search
              allowClear
              placeholder="搜索报表名称"
              aria-label="搜索报表"
              style={{ width: 280, maxWidth: "100%" }}
              value={keyword}
              onChange={(event) => setKeyword(event.target.value)}
            />
          </Space>
        </div>
        <PageState
          loading={items === null}
          error={error}
          empty={visibleItems.length === 0}
          emptyText={emptyText}
        >
          <List
            grid={{ gutter: SPACE.lg, xs: 1, sm: 2, md: 3, lg: 3, xl: 3, xxl: 3 }}
            dataSource={visibleItems}
            renderItem={(item) => {
              const meta = reportStatusMeta(item);
              const visibility = visibilityMeta(item);
              return (
                <List.Item>
                  <Card
                    hoverable
                    className="vb-report-card"
                    onClick={() => navigate(`/dashboards/${item.report_key}`)}
                    style={{ cursor: "pointer", width: "100%", height: "100%" }}
                    title={
                      <span
                        title={item.name}
                        style={{
                          display: "block",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {item.name}
                      </span>
                    }
                    /* 右上角留收藏星标；作者/管理员再带操作菜单，菜单弹层自己拦下冒泡，避免点开就跳走 */
                    extra={
                      <span
                        onClick={(event) => event.stopPropagation()}
                        style={{ display: "inline-flex", alignItems: "center", gap: 2 }}
                      >
                        <button
                          type="button"
                          className="vb-fav-btn"
                          aria-label={
                            item.is_favorite ? `取消收藏 ${item.name}` : `收藏 ${item.name}`
                          }
                          aria-pressed={Boolean(item.is_favorite)}
                          title={item.is_favorite ? "取消收藏" : "收藏"}
                          data-favorite={item.is_favorite ? "true" : "false"}
                          onClick={() => void toggleFavorite(item)}
                        >
                          {item.is_favorite ? "★" : "☆"}
                        </button>
                        {canManage(item) ? <ReportActions item={item} onChanged={load} /> : null}
                      </span>
                    }
                  >
                    <Space direction="vertical" size={SPACE.sm} style={{ width: "100%" }}>
                      <Typography.Text
                        type="secondary"
                        style={{
                          display: "block",
                          fontSize: 12,
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {item.owner_name ?? "未指定负责人"} · 更新于{" "}
                        <TimeText value={item.updated_at} />
                      </Typography.Text>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: SPACE.sm,
                        }}
                      >
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                          <span
                            aria-hidden="true"
                            style={{
                              width: 6,
                              height: 6,
                              borderRadius: 3,
                              background:
                                meta.tone === "success"
                                  ? "var(--vb-success)"
                                  : "var(--vb-text-muted)",
                            }}
                          />
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                            {meta.text}
                          </Typography.Text>
                          <Typography.Text
                            type="secondary"
                            style={{ fontSize: 12 }}
                            aria-hidden="true"
                          >
                            ·
                          </Typography.Text>
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                            {visibility.text}
                          </Typography.Text>
                        </span>
                        <span className="vb-card-arrow" aria-hidden="true">
                          →
                        </span>
                      </div>
                    </Space>
                  </Card>
                </List.Item>
              );
            }}
          />
        </PageState>
      </Space>
    </PageShell>
  );
}
