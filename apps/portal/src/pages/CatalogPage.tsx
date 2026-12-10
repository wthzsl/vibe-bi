/**
 * 报表目录：只列当前用户可见且未删除的报表（viewer 只见已上线版本，已下线的只对开发者可见）。
 * 作者本人与 admin 在卡片右上角拿到一个「⋯」菜单：上线 / 下线 / 历史版本回滚 / 删除。
 * 状态文案只有两种：已上线 / 已下线（从未上线的保存版本也算下线）；archived 不进默认列表。
 * 状态放在卡片正文，标题区只留给标题和操作菜单，长标题不再被标签挤压。
 */
import { Button, Card, Input, List, Space, Typography } from "antd";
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

  const term = keyword.trim().toLowerCase();
  const visibleItems = (items ?? []).filter(
    (item) =>
      !term ||
      item.name.toLowerCase().includes(term) ||
      (canDevelop && item.report_key.toLowerCase().includes(term)),
  );

  const emptyText = term ? (
    <Space direction="vertical" size={SPACE.sm}>
      <span>没有匹配「{keyword.trim()}」的报表</span>
      <Button size="small" onClick={() => setKeyword("")}>
        清除搜索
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
            flexWrap: "wrap",
            alignItems: "flex-end",
            justifyContent: "space-between",
            gap: SPACE.lg,
          }}
        >
          <div>
            <Typography.Title level={4} style={{ margin: 0 }}>
              报表目录
            </Typography.Title>
            <Typography.Text type="secondary">
              平台上的全部报表，点击卡片打开；需要新报表请联系平台开发者。
            </Typography.Text>
          </div>
          <Input.Search
            allowClear
            placeholder="搜索报表名称"
            aria-label="搜索报表"
            style={{ width: 320, maxWidth: "100%" }}
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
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
              return (
                <List.Item>
                  <Card
                    hoverable
                    onClick={() => navigate(`/dashboards/${item.report_key}`)}
                    style={{ cursor: "pointer", width: "100%", height: "100%" }}
                    title={
                      <span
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
                    /* 右上角只留操作菜单；菜单弹层自己拦下冒泡，避免点开就跳走 */
                    extra={
                      canManage(item) ? (
                        <span
                          onClick={(event) => event.stopPropagation()}
                          style={{ display: "inline-flex" }}
                        >
                          <ReportActions item={item} onChanged={load} />
                        </span>
                      ) : undefined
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
                        {formatUpdatedAt(item.updated_at)}
                      </Typography.Text>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: SPACE.sm,
                        }}
                      >
                        <StatusTag tone={meta.tone}>{meta.text}</StatusTag>
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          打开 →
                        </Typography.Text>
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
