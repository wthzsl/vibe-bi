/**
 * 访问令牌页：生成 / 查看 / 撤销 MCP 远程开发用的个人令牌。
 * 明文只在创建成功时展示一次，之后只能看到前缀；撤销立即失效。
 */
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError, type ApiToken, type ApiTokenCreated } from "../api";
import { PageShell } from "../components/PageShell";
import { StatusTag, type Tone } from "../components/StatusTag";
import { SPACE } from "../theme/layout";

type PermissionKey = "develop" | "query" | "publish";

const PERMISSION_OPTIONS = [
  { value: "develop", label: "开发权限（读写报表文件与素材）" },
  { value: "query", label: "查数据（看表结构、试跑 SQL）" },
  { value: "publish", label: "发布权限（上线、回滚报表）" },
];

// 界面上三档，落地仍是后端四个 scope
const SCOPES_BY_PERMISSION: Record<PermissionKey, string[]> = {
  develop: ["workspace:read", "workspace:write"],
  query: ["dev:query"],
  publish: ["report:publish"],
};

function permissionsOf(scopes: string[]): PermissionKey[] {
  const result: PermissionKey[] = [];
  if (scopes.includes("workspace:read") || scopes.includes("workspace:write")) {
    result.push("develop");
  }
  if (scopes.includes("dev:query")) result.push("query");
  if (scopes.includes("report:publish")) result.push("publish");
  return result;
}

const PERMISSION_LABELS: Record<PermissionKey, string> = {
  develop: "开发",
  query: "查数据",
  publish: "发布",
};

const STATUS_META: Record<ApiToken["status"], { tone: Tone; text: string }> = {
  active: { tone: "success", text: "可用" },
  revoked: { tone: "neutral", text: "已撤销" },
  expired: { tone: "warning", text: "已过期" },
};

function formatTime(value: string | null): string {
  if (!value) return "—";
  return value.replace("T", " ").replace("Z", "").slice(0, 16);
}

export function TokensPage() {
  const { message } = App.useApp();
  const [tokens, setTokens] = useState<ApiToken[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [created, setCreated] = useState<ApiTokenCreated | null>(null);
  const [form] = Form.useForm<{
    name: string;
    permissions: PermissionKey[];
    expires_days: number | null;
  }>();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTokens(await api.listTokens());
      setError(null);
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const onCreate = async (values: {
    name: string;
    permissions: PermissionKey[];
    expires_days: number | null;
  }) => {
    setSubmitting(true);
    try {
      const result = await api.createToken({
        name: values.name.trim(),
        scopes: values.permissions.flatMap((key) => SCOPES_BY_PERMISSION[key]),
        expires_days: values.expires_days,
      });
      setCreating(false);
      setCreated(result);
      form.resetFields();
      await load();
    } catch (err: unknown) {
      void message.error(err instanceof ApiError ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const onRevoke = async (record: ApiToken) => {
    try {
      await api.revokeToken(record.id);
      void message.success(`已撤销「${record.name}」，该令牌立即失效`);
      await load();
    } catch (err: unknown) {
      void message.error(err instanceof ApiError ? err.message : String(err));
    }
  };

  const copy = async (text: string, tip: string) => {
    try {
      await navigator.clipboard.writeText(text);
      void message.success(tip);
    } catch {
      void message.warning("复制失败，请手动选中复制");
    }
  };

  const columns: ColumnsType<ApiToken> = [
    { title: "名称", dataIndex: "name", width: 160 },
    {
      title: "令牌",
      dataIndex: "display_prefix",
      width: 150,
      render: (value: string) => <Typography.Text code>{value}…</Typography.Text>,
    },
    {
      title: "权限",
      dataIndex: "scopes",
      render: (scopes: string[]) => {
        const keys = permissionsOf(scopes);
        if (keys.length === 0) return <Typography.Text type="secondary">—</Typography.Text>;
        return (
          <Space size={[4, 4]} wrap>
            {keys.map((key) => (
              <Tag key={key}>{PERMISSION_LABELS[key]}</Tag>
            ))}
          </Space>
        );
      },
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 90,
      render: (status: ApiToken["status"]) => (
        <StatusTag tone={STATUS_META[status].tone}>{STATUS_META[status].text}</StatusTag>
      ),
    },
    {
      title: "过期时间",
      dataIndex: "expires_at",
      width: 150,
      render: (value: string | null) => (value ? formatTime(value) : "长期有效"),
    },
    { title: "最后使用", dataIndex: "last_used_at", width: 150, render: formatTime },
    {
      title: "操作",
      key: "actions",
      width: 100,
      render: (_, record) =>
        record.status === "active" ? (
          <Popconfirm
            title="撤销后立即失效，确定？"
            okText="撤销"
            cancelText="取消"
            onConfirm={() => void onRevoke(record)}
          >
            <Button size="small" danger type="link">
              撤销
            </Button>
          </Popconfirm>
        ) : (
          <Typography.Text type="secondary">—</Typography.Text>
        ),
    },
  ];

  return (
    <PageShell
      actions={
        <Button type="primary" onClick={() => setCreating(true)}>
          生成令牌
        </Button>
      }
    >
      <Space direction="vertical" size={SPACE.lg} style={{ width: "100%" }}>
        <Card>
          <Typography.Paragraph type="secondary" style={{ marginTop: 0 }}>
            远程开发（Qoder + MCP 插件）用这里的令牌代替登录态：令牌代表你的身份与权限，
            撤销后立即失效。令牌只在生成时显示一次，请当场复制保存。
          </Typography.Paragraph>
          <Typography.Paragraph type="secondary" style={{ marginBottom: SPACE.md }}>
            权限决定 MCP 里能做什么：勾「开发」可读写报表文件与素材；勾「查数据」可在 Doris
            里看表结构、试跑 SQL；勾「发布」可上线、回滚报表。只做开发时勾前两项即可。
          </Typography.Paragraph>
          {error && (
            <Alert type="error" showIcon message={error} style={{ marginBottom: SPACE.md }} />
          )}
          <Table
            rowKey="id"
            size="small"
            loading={loading}
            columns={columns}
            dataSource={tokens}
            pagination={false}
            locale={{ emptyText: "还没有令牌，点右上角「生成令牌」新建一个" }}
          />
        </Card>

        <Card title="在 Qoder 里配置" size="small">
          <Typography.Paragraph type="secondary" style={{ marginBottom: 8 }}>
            新增一个 MCP 服务器（类型 stdio），填两个环境变量即可：
          </Typography.Paragraph>
          <Typography.Paragraph style={{ marginBottom: 0 }}>
            <Typography.Text code>VIBE_API_URL</Typography.Text>
            {" = 平台地址，如 http://127.0.0.1:8000；"}
            <Typography.Text code>VIBE_TOKEN</Typography.Text>
            {" = 上面生成的令牌。"}
          </Typography.Paragraph>
        </Card>
      </Space>

      <Modal
        open={creating}
        title="生成访问令牌"
        okText="生成"
        cancelText="取消"
        confirmLoading={submitting}
        onCancel={() => {
          setCreating(false);
          form.resetFields();
        }}
        onOk={() => form.submit()}
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={(values) => void onCreate(values)}
          initialValues={{
            permissions: ["develop", "query"],
            expires_days: 90,
          }}
        >
          <Form.Item
            name="name"
            label="用途名称"
            rules={[{ required: true, message: "给令牌起个名字，比如 qoder-笔记本" }]}
          >
            <Input placeholder="如 qoder-笔记本" maxLength={64} />
          </Form.Item>
          <Form.Item
            name="permissions"
            label="权限"
            rules={[{ required: true, message: "至少选一项" }]}
          >
            <Checkbox.Group options={PERMISSION_OPTIONS} />
          </Form.Item>
          <Form.Item name="expires_days" label="有效期">
            <Select
              options={[
                { value: 30, label: "30 天" },
                { value: 90, label: "90 天" },
                { value: 180, label: "180 天" },
                { value: 365, label: "365 天" },
              ]}
            />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={created !== null}
        title="令牌已生成（只显示这一次）"
        okText="我已保存"
        onOk={() => setCreated(null)}
        onCancel={() => setCreated(null)}
        width={620}
      >
        {created && (
          <Space direction="vertical" size={12} style={{ width: "100%" }}>
            <Alert type="warning" showIcon message="关闭后无法再次查看明文，只能重新生成。" />
            <div>
              <Typography.Text strong>令牌</Typography.Text>
              <Typography.Paragraph copyable={{ text: created.token }} style={{ marginBottom: 0 }}>
                <Typography.Text code>{created.token}</Typography.Text>
              </Typography.Paragraph>
            </div>
            <div>
              <Typography.Text strong>MCP 环境变量</Typography.Text>
              <pre
                style={{
                  margin: "8px 0 0",
                  padding: 12,
                  borderRadius: 8,
                  background: "var(--vb-secondary)",
                  color: "var(--vb-foreground)",
                  fontSize: 12,
                  overflowX: "auto",
                }}
              >
                {Object.entries(created.mcp_env)
                  .map(([key, value]) => `${key}=${value}`)
                  .join("\n")}
              </pre>
              <Button
                size="small"
                style={{ marginTop: 8 }}
                onClick={() =>
                  void copy(
                    Object.entries(created.mcp_env)
                      .map(([key, value]) => `${key}=${value}`)
                      .join("\n"),
                    "已复制环境变量",
                  )
                }
              >
                复制环境变量
              </Button>
            </div>
          </Space>
        )}
      </Modal>
    </PageShell>
  );
}
