/**
 * 管理页：用户角色与属性、报表可见范围、审计流水（仅 admin 可进）。
 */
import { App, Button, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Typography } from "antd";
import { useCallback, useEffect, useState } from "react";

import { api, type AdminUser, type AuditItem, type DashboardSummary, type RoleItem } from "../api";
import { PageShell } from "../components/PageShell";
import { StatusTag } from "../components/StatusTag";

function UsersTab() {
  const { message } = App.useApp();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [form] = Form.useForm<{ attributes: string }>();

  const reload = useCallback(async () => {
    const [nextUsers, nextRoles] = await Promise.all([api.adminUsers(), api.adminRoles()]);
    setUsers(nextUsers);
    setRoles(nextRoles);
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const changeRoles = async (user: AdminUser, codes: string[]) => {
    try {
      await api.adminUpdateRoles(user.id, codes);
      message.success(`已更新 ${user.name} 的角色`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const saveAttributes = async () => {
    if (!editing) return;
    try {
      const parsed = JSON.parse(form.getFieldValue("attributes") || "{}") as Record<string, string>;
      await api.adminUpdateAttributes(editing.id, parsed);
      message.success("属性已保存（行级权限下次查询生效）");
      setEditing(null);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <Table<AdminUser>
        rowKey="id"
        size="small"
        dataSource={users}
        pagination={false}
        columns={[
          { title: "用户", dataIndex: "name" },
          { title: "账号", dataIndex: "external_id" },
          { title: "部门", dataIndex: "department", render: (v: string | null) => v ?? "-" },
          {
            title: "角色",
            dataIndex: "roles",
            render: (value: string[], row) => (
              <Select
                mode="multiple"
                size="small"
                aria-label={`${row.name} 角色`}
                style={{ minWidth: 180 }}
                value={value}
                options={roles.map((role) => ({ value: role.code, label: role.name }))}
                onChange={(codes) => void changeRoles(row, codes)}
              />
            ),
          },
          {
            title: "属性",
            key: "attributes",
            render: (_: unknown, row) => (
              <Button size="small" onClick={() => setEditing(row)}>
                编辑
              </Button>
            ),
          },
        ]}
      />
      <Modal
        open={!!editing}
        title={`用户属性 · ${editing?.name ?? ""}`}
        onCancel={() => setEditing(null)}
        onOk={() => void saveAttributes()}
        okText="保存"
      >
        <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
          逗号分隔的键值对列表，示例：{`{"org_code": "ALL", "dept_id": "D001"}`}；值 ALL
          表示不限制。
        </Typography.Paragraph>
        <Form form={form} layout="vertical">
          <Form.Item label="属性 JSON" name="attributes">
            <Input.TextArea rows={5} aria-label="属性 JSON" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

function AuditTab() {
  const [rows, setRows] = useState<AuditItem[]>([]);
  useEffect(() => {
    void api.adminAudit(100).then(setRows);
  }, []);
  return (
    <Table<AuditItem>
      rowKey="id"
      size="small"
      dataSource={rows}
      columns={[
        { title: "时间", dataIndex: "created_at", width: 200 },
        { title: "动作", dataIndex: "action", render: (v: string) => <Tag>{v}</Tag> },
        { title: "对象", dataIndex: "target" },
        { title: "操作人 ID", dataIndex: "user_id", width: 100 },
        { title: "详情", dataIndex: "detail" },
      ]}
    />
  );
}

function VisibilityTab() {
  const { message } = App.useApp();
  const [items, setItems] = useState<DashboardSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<DashboardSummary | null>(null);
  const [scope, setScope] = useState<"all" | "users" | "roles" | "departments">("all");
  const [targets, setTargets] = useState<string[]>([]);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await api.listDashboards());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const save = async () => {
    if (!editing) return;
    if (scope !== "all" && targets.length === 0) {
      message.error("指定范围至少需要一个对象标识");
      return;
    }
    try {
      await api.updateVisibility(editing.report_key, scope, scope === "all" ? [] : targets);
      message.success(`${editing.name} 可见范围已更新`);
      setEditing(null);
      setTargets([]);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <Table<DashboardSummary>
        rowKey="report_key"
        size="small"
        loading={loading}
        dataSource={items}
        columns={[
          { title: "报表", dataIndex: "name" },
          { title: "标识", dataIndex: "report_key" },
          {
            title: "可见范围",
            dataIndex: "visibility_scope",
            render: (v: string) => (
              <StatusTag tone={v === "all" ? "success" : "warning"}>
                {v === "all" ? "全员" : "指定范围"}
              </StatusTag>
            ),
          },
          {
            title: "操作",
            key: "action",
            render: (_: unknown, row) => (
              <Button
                size="small"
                onClick={() => {
                  setEditing(row);
                  setScope("all");
                  setTargets([]);
                }}
              >
                配置
              </Button>
            ),
          },
        ]}
      />
      <Modal
        open={!!editing}
        title={`可见范围 · ${editing?.name ?? ""}`}
        onCancel={() => setEditing(null)}
        onOk={() => void save()}
        okText="保存"
      >
        <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
          选“全员”时所有登录用户可见；选用户/角色/部门时需填写具体标识（用户名、角色
          code、部门名）。
        </Typography.Paragraph>
        <Space direction="vertical" style={{ width: "100%" }}>
          <Select
            style={{ width: "100%" }}
            aria-label="可见类型"
            value={scope}
            onChange={(value) => setScope(value)}
            options={[
              { value: "all", label: "全员可见" },
              { value: "users", label: "指定用户" },
              { value: "roles", label: "指定角色" },
              { value: "departments", label: "指定部门" },
            ]}
          />
          {scope !== "all" && (
            <Select
              mode="tags"
              style={{ width: "100%" }}
              placeholder="输入标识后回车"
              aria-label="可见对象"
              value={targets}
              onChange={setTargets}
              options={[]}
            />
          )}
        </Space>
      </Modal>
    </>
  );
}

export function AdminPage() {
  return (
    <PageShell>
      <Tabs
        items={[
          { key: "users", label: "用户与角色", children: <UsersTab /> },
          { key: "visibility", label: "报表可见范围", children: <VisibilityTab /> },
          { key: "audit", label: "审计日志", children: <AuditTab /> },
        ]}
      />
    </PageShell>
  );
}
