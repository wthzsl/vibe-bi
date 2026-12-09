/**
 * 分享链接治理：集中查看已生成的免登录链接、随时单独撤销。
 * 开发者只看自己生成的，admin 看全部；链接取数继承生成人的行级权限，
 * 生成人是「全量」数据范围时在列表里明确标出，避免无感知放出全公司数据。
 */
import { App, Button, Card, Popconfirm, Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, type ShareListItem } from "../api";
import { copyText } from "../clipboard";
import { PageShell } from "../components/PageShell";
import { PageState } from "../components/PageState";
import { StatusTag, type Tone } from "../components/StatusTag";
import { formatUpdatedAt } from "../reportStatus";

const STATUS_META: Record<ShareListItem["status"], { text: string; tone: Tone }> = {
  active: { text: "可用", tone: "success" },
  expired: { text: "已过期", tone: "warning" },
  offline: { text: "报表已下线", tone: "neutral" },
};

export function SharesPage() {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [items, setItems] = useState<ShareListItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await api.listShares());
      setError(null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const onCopy = async (record: ShareListItem) => {
    const url = `${window.location.origin}/s/${record.token}`;
    const ok = await copyText(url);
    if (ok) message.success("链接已复制");
    else message.warning("浏览器拒绝了复制，请手动选中地址复制");
  };

  const onRevoke = async (record: ShareListItem) => {
    try {
      await api.revokeShare(record.id);
      message.success(`已撤销「${record.report_name}」的分享链接，打开即失效`);
      await load();
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const columns: ColumnsType<ShareListItem> = [
    {
      title: "报表",
      dataIndex: "report_name",
      render: (name: string, record) => (
        <Typography.Link onClick={() => void navigate(`/dashboards/${record.report_key}`)}>
          {name}
        </Typography.Link>
      ),
    },
    {
      title: "数据范围",
      dataIndex: "creator_scope",
      width: 110,
      render: (scope: string | null) =>
        scope?.toUpperCase() === "ALL" ? <Tag color="red">全量数据</Tag> : <Tag>指定范围</Tag>,
    },
    {
      title: "生成人",
      dataIndex: "created_by_name",
      width: 120,
      render: (value: string | null) => value ?? "—",
    },
    {
      title: "生成时间",
      dataIndex: "created_at",
      width: 150,
      render: formatUpdatedAt,
    },
    {
      title: "过期时间",
      dataIndex: "expires_at",
      width: 150,
      render: (value: string | null) => (value ? formatUpdatedAt(value) : "长期有效"),
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 100,
      render: (status: ShareListItem["status"]) => (
        <StatusTag tone={STATUS_META[status].tone}>{STATUS_META[status].text}</StatusTag>
      ),
    },
    {
      title: "访问",
      dataIndex: "visit_count",
      width: 130,
      render: (count: number, record) => (
        <Space direction="vertical" size={0}>
          <Typography.Text>{count} 次</Typography.Text>
          {record.last_visited_at && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              最近 {formatUpdatedAt(record.last_visited_at)}
            </Typography.Text>
          )}
        </Space>
      ),
    },
    {
      title: "操作",
      key: "actions",
      width: 130,
      render: (_: unknown, record) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => void onCopy(record)}>
            复制
          </Button>
          <Popconfirm
            title="撤销后链接立即失效，确定？"
            okText="确认撤销"
            cancelText="取消"
            onConfirm={() => void onRevoke(record)}
          >
            <Button size="small" type="link" danger>
              撤销
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <PageShell>
      <Card>
        <Typography.Paragraph type="secondary" style={{ marginTop: 0 }}>
          分享链接免登录即可打开，取数权限继承生成人：生成人是「全量数据」时，拿到链接的人能看到全部组织的数据。
          链接泄露或不再需要时，在这里随时单独撤销。
        </Typography.Paragraph>
        <PageState
          loading={items === null}
          error={error}
          empty={items?.length === 0}
          emptyText="还没有分享链接，在报表目录的卡片菜单里生成"
        >
          <Table
            rowKey="id"
            size="small"
            columns={columns}
            dataSource={items ?? []}
            pagination={false}
          />
        </PageState>
      </Card>
    </PageShell>
  );
}
