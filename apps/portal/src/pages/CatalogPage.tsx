/**
 * 报表目录：只列当前用户可见且未删除的报表（viewer 只见已上线版本，已下线的只对开发者可见）。
 * 作者本人与 admin 在卡片右上角拿到一个「⋯」菜单：上线 / 下线 / 历史版本回滚 / 删除。
 * 状态文案统一走 reportStatusMeta：已上线 / 草稿 / 已下线；archived 不进默认列表。
 * 内部标识 report_key 只对开发者展示，业务用户只看名称、负责人与更新时间。
 */
import { Card, Input, List, Space, Typography } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, type DashboardSummary } from "../api";
import { useAuth } from "../auth";
import { PageShell } from "../components/PageShell";
import { PageState } from "../components/PageState";
import { ReportActions } from "../components/ReportActions";
import { StatusTag } from "../components/StatusTag";
import { formatUpdatedAt, reportStatusMeta } from "../reportStatus";
import { SPACE } from "../theme/layout";

export function CatalogPage() {
  const navigate = useNavigate();
  // message 由 main.tsx 的 antd <App> 提供（与 Token 页一致）
  const { profile } = useAuth();
  const [items, setItems] = useState<DashboardSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [keyword, setKeyword] = useState("");

  const isAdmin = profile?.roles.includes("admin") ?? false;
  const canDevelop = isAdmin || (profile?.roles.includes("developer") ?? false);

  const load = useCallback(async () => {
    try {
      setItems(await api.listDashboards());
      setError(null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /** 只有作者本人或 admin 能拿到这张报表的操作菜单 */
  const canManage = (item: DashboardSummary) =>
    isAdmin || (item.owner_id != null && item.owner_id === profile?.id);

  const term = keyword.trim().toLowerCase();
  const visibleItems = (items ?? []).filter(
    (item) =>
      !term ||
      item.name.toLowerCase().includes(term) ||
      (canDevelop && item.report_key.toLowerCase().includes(term)),
  );

  return (
    <PageShell>
      <Space direction="vertical" size={SPACE.lg} style={{ width: "100%" }}>
        <Input.Search
          allowClear
          placeholder="搜索报表名称"
          aria-label="搜索报表"
          style={{ maxWidth: 320 }}
          value={keyword}
          onChange={(event) => setKeyword(event.target.value)}
        />
        <PageState
          loading={items === null}
          error={error}
          empty={visibleItems.length === 0}
          emptyText={term ? "没有匹配的报表" : "暂无可见报表"}
        >
          <List
            grid={{ gutter: SPACE.lg, xs: 1, sm: 2, md: 3 }}
            dataSource={visibleItems}
            renderItem={(item) => {
              const meta = reportStatusMeta(item);
              return (
                <List.Item>
                  <Card
                    hoverable
                    onClick={() => navigate(`/dashboards/${item.report_key}`)}
                    style={{ cursor: "pointer", width: "100%" }}
                    title={item.name}
                    /* 右上角：状态标签 + 操作菜单（菜单与弹层自己拦下冒泡） */
                    extra={
                      <span
                        // 操作区（含从它里弹出来的 Modal/Select 弹层）的点击不能冒到卡片 onClick，
                        // 否则点按钮就跳进报表页、弹窗跟着被卸载
                        onClick={(event) => event.stopPropagation()}
                        style={{ display: "inline-flex", gap: SPACE.sm, alignItems: "center" }}
                      >
                        <StatusTag tone={meta.tone}>{meta.text}</StatusTag>
                        {canManage(item) && <ReportActions item={item} onChanged={load} />}
                      </span>
                    }
                  >
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {item.owner_name ?? "未指定负责人"} · 更新 {formatUpdatedAt(item.updated_at)}
                      {canDevelop && <> · {item.report_key}</>}
                    </Typography.Text>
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
