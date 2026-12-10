/**
 * 开发者工作台：我的报表列表（状态：已上线 / 已下线）+ 四步上手指引。
 * 列表优先；指引只在还没有作品时自动展开，平时收在列表下方，不占首屏。
 * 只面向 developer / admin；数据复用报表列表接口，按 owner_id 过滤出「我的报表」。
 */
import { App, Button, Card, Collapse, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, type DashboardSummary } from "../api";
import { useAuth } from "../auth";
import { PageShell } from "../components/PageShell";
import { PageState } from "../components/PageState";
import { StatusTag } from "../components/StatusTag";
import { TimeText } from "../components/TimeText";
import { reportStatusMeta } from "../reportStatus";
import { SPACE } from "../theme/layout";

const { Paragraph, Text } = Typography;

const STEP_TITLES = ["生成访问令牌", "配置 MCP 服务器", "让 AI 开发看板", "上线"];

export function WorkbenchPage() {
  const { message } = App.useApp();
  const { profile } = useAuth();
  const navigate = useNavigate();
  const [items, setItems] = useState<DashboardSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [guideOpen, setGuideOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      setItems(await api.listDashboards());
      setError(null);
    } catch {
      setError("报表加载失败，请稍后重试");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const mine = (items ?? []).filter(
    (item) => item.status !== "archived" && item.owner_id === profile?.id,
  );

  // 数据到位后再决定指引开合：只有还没有作品的人才默认展开
  useEffect(() => {
    if (items === null) return;
    const count = items.filter(
      (item) => item.status !== "archived" && item.owner_id === profile?.id,
    ).length;
    setGuideOpen(count === 0);
  }, [items, profile?.id]);

  const goOnline = async (item: DashboardSummary) => {
    try {
      await api.updateStatus(item.report_key, "active");
      message.success(`「${item.name}」已上线，业务同事现在可以看到`);
      await load();
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const online = mine.filter((item) => reportStatusMeta(item).text === "已上线").length;
  const offline = mine.length - online;

  const mcpConfig = JSON.stringify(
    {
      type: "http",
      url: `${window.location.origin}/mcp`,
      headers: { Authorization: "Bearer vbt_xxxxxxxx" },
    },
    null,
    2,
  );

  const copyConfig = async () => {
    try {
      await navigator.clipboard.writeText(mcpConfig);
      message.success("MCP 配置已复制");
    } catch {
      message.error("复制失败，请手动选中配置复制");
    }
  };

  const guide = (
    <Space direction="vertical" size={SPACE.sm} style={{ width: "100%" }}>
      <Text strong>1. {STEP_TITLES[0]}</Text>
      <Paragraph type="secondary" style={{ margin: 0 }}>
        在「访问令牌」页新建令牌，只需填用途名称和有效期（默认 90
        天）。令牌权限自动跟随你的账号角色，无需再勾选任何权限。
      </Paragraph>
      <Button size="small" onClick={() => void navigate("/tokens")}>
        去生成令牌
      </Button>

      <Text strong style={{ marginTop: SPACE.sm }}>
        2. {STEP_TITLES[1]}
      </Text>
      <Paragraph type="secondary" style={{ margin: 0 }}>
        在 Qoder / Claude 的 MCP 服务器设置里新增一项，类型选 HTTP（Streamable HTTP），把下面这段
        JSON 整段粘进去：url 填平台地址 + /mcp，headers 填令牌。不需要填
        command，也不用在本机安装任何程序；令牌换成生成时弹窗里给你的那串 vbt_ 开头的明文。
      </Paragraph>
      <pre
        style={{
          margin: 0,
          padding: SPACE.md,
          background: "var(--vb-background)",
          border: "1px solid var(--vb-border)",
          borderRadius: 6,
          overflowX: "auto",
          fontSize: 12,
        }}
      >
        {mcpConfig}
      </pre>
      <Button size="small" onClick={() => void copyConfig()}>
        复制配置
      </Button>

      <Text strong style={{ marginTop: SPACE.sm }}>
        3. {STEP_TITLES[2]}
      </Text>
      <Paragraph type="secondary" style={{ margin: 0 }}>
        直接对 AI 说：「读一下模型清单，帮我建一张 XX 报表」。AI
        会建文件、写页面、打开预览，改到满意为止。
      </Paragraph>

      <Text strong style={{ marginTop: SPACE.sm }}>
        4. {STEP_TITLES[3]}
      </Text>
      <Paragraph type="secondary" style={{ margin: 0 }}>
        让 AI 保存版本。新报表保存后是下线状态，要在「报表目录」卡片菜单点「上线」业务同事才能看到；
        已上线的报表再保存会直接替换线上版本，不用重新上线。
      </Paragraph>
    </Space>
  );

  const columns: ColumnsType<DashboardSummary> = [
    {
      title: "报表",
      dataIndex: "name",
      render: (name: string) => <Typography.Text>{name}</Typography.Text>,
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 100,
      render: (_: unknown, item) => {
        const m = reportStatusMeta(item);
        return <StatusTag tone={m.tone}>{m.text}</StatusTag>;
      },
    },
    {
      title: "版本",
      dataIndex: "current_version",
      width: 80,
      render: (version: number | null) => (version ? `v${version}` : "—"),
    },
    {
      title: "最后更新",
      dataIndex: "updated_at",
      width: 160,
      render: (value: string | null) => <TimeText value={value} />,
    },
    {
      title: "操作",
      key: "action",
      width: 150,
      render: (_: unknown, item) => {
        const canGoOnline =
          !(item.status === "active" && item.current_version != null) &&
          item.current_version != null;
        return (
          <Space size={0}>
            <Button
              size="small"
              type="link"
              onClick={() => void navigate(`/dashboards/${item.report_key}`)}
            >
              打开
            </Button>
            {canGoOnline && (
              <Button size="small" type="link" onClick={() => void goOnline(item)}>
                上线
              </Button>
            )}
          </Space>
        );
      },
    },
  ];

  return (
    <PageShell>
      <Space direction="vertical" size={SPACE.lg} style={{ width: "100%" }}>
        <Card
          bordered={false}
          style={{ boxShadow: "none" }}
          title="我的报表"
          extra={
            items === null ? undefined : (
              <Space size={SPACE.lg}>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  全部 {mine.length}
                </Text>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  已上线 {online}
                </Text>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  已下线 {offline}
                </Text>
              </Space>
            )
          }
        >
          <PageState
            loading={items === null}
            error={error}
            empty={mine.length === 0}
            emptyText="还没有报表，按下方四步上手指引做第一张"
          >
            <Table
              rowKey="report_key"
              columns={columns}
              dataSource={mine}
              pagination={false}
              size="small"
            />
          </PageState>
        </Card>

        <Collapse
          ghost
          activeKey={guideOpen ? ["guide"] : []}
          onChange={(keys) => setGuideOpen((Array.isArray(keys) ? keys : [keys]).length > 0)}
          items={[{ key: "guide", label: "第一次做看板？查看四步上手指引", children: guide }]}
        />
      </Space>
    </PageShell>
  );
}
