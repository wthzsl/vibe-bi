/**
 * 开发者工作台：四步上手指引 + 我的作品列表（状态：已上线 / 已下线）。
 * 只面向 developer / admin；数据复用报表列表接口，按 owner_id 过滤出「我的作品」。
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
import { formatUpdatedAt, reportStatusMeta } from "../reportStatus";
import { SPACE } from "../theme/layout";

const { Paragraph, Text } = Typography;

const STEP_TITLES = ["生成访问令牌", "配置 MCP 服务器", "让 AI 开发看板", "发布上线"];

export function WorkbenchPage() {
  const { message } = App.useApp();
  const { profile } = useAuth();
  const navigate = useNavigate();
  const [items, setItems] = useState<DashboardSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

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

  const publish = async (item: DashboardSummary) => {
    try {
      await api.publish(item.report_key);
      message.success(`「${item.name}」已发布上线，业务同事现在可以看到`);
      await load();
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const mine = (items ?? []).filter(
    (item) => item.status !== "archived" && item.owner_id === profile?.id,
  );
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
        让 AI
        保存版本并发布；发布后业务同事在「报表目录」就能看到。下线、回滚也在目录卡片的管理菜单里。
      </Paragraph>
    </Space>
  );

  const columns: ColumnsType<DashboardSummary> = [
    {
      title: "作品",
      dataIndex: "name",
      render: (name: string, item) => (
        <Typography.Link onClick={() => void navigate(`/dashboards/${item.report_key}`)}>
          {name}
        </Typography.Link>
      ),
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
      render: (value: string | null) => formatUpdatedAt(value),
    },
    {
      title: "操作",
      key: "action",
      width: 150,
      render: (_: unknown, item) => {
        const draft = item.status === "active" && item.current_version == null;
        return (
          <Space size={0}>
            <Button
              size="small"
              type="link"
              onClick={() => void navigate(`/dashboards/${item.report_key}`)}
            >
              打开
            </Button>
            {draft && (
              <Button size="small" type="link" onClick={() => void publish(item)}>
                发布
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
        <Card title="第一次做看板？按四步来">
          <Collapse
            ghost
            defaultActiveKey={mine.length === 0 ? ["guide"] : []}
            items={[{ key: "guide", label: "展开 / 收起上手指引", children: guide }]}
          />
        </Card>

        <Card
          title="我的作品"
          extra={
            <Space size={SPACE.lg}>
              <Text type="secondary">全部 {mine.length}</Text>
              <Text type="secondary">已上线 {online}</Text>
              <Text type="secondary">未上线 {offline}</Text>
            </Space>
          }
        >
          <PageState
            loading={items === null}
            error={error}
            empty={mine.length === 0}
            emptyText="还没有作品，按上面四步开始做第一张报表"
          >
            <Table
              rowKey="report_key"
              columns={columns}
              dataSource={mine}
              pagination={false}
              size="middle"
            />
          </PageState>
        </Card>
      </Space>
    </PageShell>
  );
}
