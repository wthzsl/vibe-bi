/**
 * 管理页：用户角色与属性、报表可见范围、审计流水（仅 admin 可进）。
 */
import {
  Alert,
  App,
  Button,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { useCallback, useEffect, useState } from "react";

import { api, type AdminUser, type AuditItem, type DashboardSummary, type RoleItem } from "../api";
import { PageShell } from "../components/PageShell";
import { StatusTag } from "../components/StatusTag";

// 角色层级：管理 > 开发 > 查看
const ROLE_ORDER = ["admin", "developer", "viewer"];

function roleRank(code: string): number {
  const index = ROLE_ORDER.indexOf(code);
  return index === -1 ? ROLE_ORDER.length : index;
}

function UsersTab() {
  const { message } = App.useApp();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [creating, setCreating] = useState(false);
  const [resetting, setResetting] = useState<AdminUser | null>(null);
  const [form] = Form.useForm<{
    employee_id: string;
    name: string;
    department?: string;
    data_scope_mode: "all" | "custom";
    data_scope_codes?: string;
  }>();
  const [createForm] = Form.useForm<{
    employee_id: string;
    password: string;
    name?: string;
    department?: string;
    role: string;
    data_scope_mode: "all" | "custom";
    data_scope_codes?: string;
  }>();
  const [resetForm] = Form.useForm<{ password: string }>();
  const scopeMode = Form.useWatch("data_scope_mode", createForm);
  const attrScopeMode = Form.useWatch("data_scope_mode", form);

  const reload = useCallback(async () => {
    const [nextUsers, nextRoles] = await Promise.all([api.adminUsers(), api.adminRoles()]);
    setUsers(nextUsers);
    setRoles(nextRoles);
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const changeRoles = async (user: AdminUser, role: string) => {
    try {
      await api.adminUpdateRole(user.id, role);
      message.success(`已更新 ${user.name} 的角色`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  /** 属性表单保存：资料走 PATCH，数据范围等键走 attributes；未知键原样保留 */
  const saveAttributes = async () => {
    if (!editing) return;
    try {
      const values = await form.validateFields();
      const employee_id = values.employee_id.trim();
      await api.adminUpdateUser(editing.id, {
        name: values.name.trim(),
        department: (values.department ?? "").trim(),
        employee_id,
      });
      const extras = Object.fromEntries(
        Object.entries(editing.attributes ?? {}).filter(
          ([key]) => key !== "employee_id" && key !== "org_code",
        ),
      );
      await api.adminUpdateAttributes(editing.id, {
        ...extras,
        employee_id,
        org_code: values.data_scope_mode === "all" ? "ALL" : (values.data_scope_codes ?? "").trim(),
      });
      message.success(`已保存 ${values.name} 的资料与属性`);
      setEditing(null);
      await reload();
    } catch (err) {
      // 表单校验失败抛的是 errorFields 对象，不是 Error，静默让表单项自己标红
      if (err instanceof Error) message.error(err.message);
    }
  };

  const createUser = async () => {
    try {
      const values = await createForm.validateFields();
      await api.adminCreateUser({
        employee_id: values.employee_id.trim(),
        password: values.password,
        name: values.name,
        department: values.department,
        role: values.role,
        data_scope:
          values.data_scope_mode === "custom" ? (values.data_scope_codes ?? "").trim() : "ALL",
      });
      message.success(`已创建用户 ${values.name || values.employee_id}`);
      setCreating(false);
      createForm.resetFields();
      await reload();
    } catch (err) {
      if (err instanceof Error) message.error(err.message);
    }
  };

  const resetPassword = async () => {
    if (!resetting) return;
    try {
      const values = await resetForm.validateFields();
      await api.adminResetPassword(resetting.id, values.password);
      message.success(`已重置 ${resetting.name} 的密码`);
      setResetting(null);
      resetForm.resetFields();
    } catch (err) {
      if (err instanceof Error) message.error(err.message);
    }
  };

  const removeUser = async (user: AdminUser) => {
    try {
      await api.adminDeleteUser(user.id);
      message.success(`已删除用户 ${user.name}`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const roleOptions = [...roles]
    .sort((a, b) => roleRank(a.code) - roleRank(b.code))
    .map((role) => ({ value: role.code, label: role.name }));

  // 属性弹窗按当前 org_code 回填数据范围：ALL 或具体组织编码
  const attrOrgCode = (editing?.attributes?.org_code ?? "").trim();
  const attrScopeAll = attrOrgCode.toUpperCase() === "ALL";

  return (
    <>
      <Space style={{ marginBottom: 12 }}>
        <Button type="primary" onClick={() => setCreating(true)}>
          新建用户
        </Button>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          用户由管理员创建；每人一个角色，权限从高到低：管理 &gt; 开发 &gt; 查看。
        </Typography.Text>
      </Space>
      <Table<AdminUser>
        rowKey="id"
        size="small"
        dataSource={users}
        pagination={false}
        columns={[
          {
            title: "工号",
            key: "employee_id",
            render: (_: unknown, row) => row.attributes?.employee_id ?? "-",
          },
          { title: "姓名", dataIndex: "name" },
          { title: "部门", dataIndex: "department", render: (v: string | null) => v ?? "-" },
          {
            title: "角色",
            dataIndex: "roles",
            render: (value: string[], row) => (
              <Select
                size="small"
                aria-label={`${row.name} 角色`}
                style={{ minWidth: 160 }}
                value={value[0]}
                placeholder="未分配"
                options={roleOptions}
                onChange={(role) => void changeRoles(row, role)}
              />
            ),
          },
          {
            title: "操作",
            key: "actions",
            render: (_: unknown, row) => (
              <Space size={4}>
                <Button size="small" onClick={() => setEditing(row)}>
                  属性
                </Button>
                <Button size="small" onClick={() => setResetting(row)}>
                  重置密码
                </Button>
                <Popconfirm
                  title={`删除用户 ${row.name}？`}
                  description="登录与令牌立即失效，其报表与分享链接保留。"
                  okText="确认删除"
                  okButtonProps={{ danger: true }}
                  onConfirm={() => void removeUser(row)}
                >
                  <Button size="small" danger>
                    删除
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={creating}
        title="新建用户"
        onCancel={() => setCreating(false)}
        onOk={() => void createUser()}
        okText="创建"
        destroyOnClose
      >
        <Form
          form={createForm}
          layout="vertical"
          initialValues={{ role: "viewer", data_scope_mode: "all" }}
          preserve={false}
        >
          <Form.Item
            label="工号"
            name="employee_id"
            rules={[
              { required: true, message: "请输入工号" },
              { max: 64, message: "最多 64 字" },
            ]}
            extra="工号即登录名，也用于按人做行级过滤"
          >
            <Input aria-label="工号" placeholder="如 EMP001" autoComplete="off" />
          </Form.Item>
          <Form.Item
            label="初始密码"
            name="password"
            rules={[
              { required: true, message: "请输入初始密码" },
              { min: 8, message: "至少 8 位" },
            ]}
          >
            <Input.Password aria-label="初始密码" autoComplete="new-password" />
          </Form.Item>
          <Form.Item label="姓名" name="name">
            <Input aria-label="姓名" placeholder="默认与工号相同" />
          </Form.Item>
          <Form.Item label="部门" name="department">
            <Input aria-label="部门" placeholder="如 示例部门" />
          </Form.Item>
          <Form.Item
            label="数据范围"
            name="data_scope_mode"
            rules={[{ required: true, message: "请选择数据范围" }]}
            extra="决定该账号在带行级过滤的报表里能看到哪些组织的数据"
          >
            <Select
              aria-label="数据范围"
              options={[
                { value: "all", label: "全部数据" },
                { value: "custom", label: "指定范围" },
              ]}
            />
          </Form.Item>
          {scopeMode === "custom" ? (
            <Form.Item
              label="组织编码"
              name="data_scope_codes"
              rules={[{ required: true, message: "请填写组织编码" }]}
              extra="多个用英文逗号分隔"
            >
              <Input aria-label="组织编码" placeholder="如 ORG01,ORG02" />
            </Form.Item>
          ) : (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message="选「全部数据」时能看到所有组织的数据；人力、业绩等敏感报表请改用「指定范围」。"
            />
          )}
          <Form.Item label="角色" name="role" rules={[{ required: true, message: "请选择角色" }]}>
            <Select aria-label="角色" options={roleOptions} />
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        open={!!resetting}
        title={`重置密码 · ${resetting?.name ?? ""}`}
        onCancel={() => setResetting(null)}
        onOk={() => void resetPassword()}
        okText="重置"
        destroyOnClose
      >
        <Form form={resetForm} layout="vertical" preserve={false}>
          <Form.Item
            label="新密码"
            name="password"
            rules={[
              { required: true, message: "请输入新密码" },
              { min: 8, message: "至少 8 位" },
            ]}
          >
            <Input.Password aria-label="新密码" autoComplete="new-password" />
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        open={!!editing}
        title={`用户属性 · ${editing?.name ?? ""}`}
        onCancel={() => setEditing(null)}
        onOk={() => void saveAttributes()}
        okText="保存"
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          preserve={false}
          initialValues={{
            employee_id: editing?.attributes?.employee_id ?? "",
            name: editing?.name ?? "",
            department: editing?.department ?? "",
            data_scope_mode: attrScopeAll ? "all" : "custom",
            data_scope_codes: attrScopeAll ? "" : attrOrgCode,
          }}
        >
          <Form.Item
            label="工号"
            name="employee_id"
            rules={[
              { required: true, message: "请输入工号" },
              { max: 64, message: "最多 64 字" },
            ]}
            extra="工号即登录名，改动后需用新工号登录；也用于按人做行级过滤"
          >
            <Input aria-label="工号" placeholder="如 EMP001" autoComplete="off" />
          </Form.Item>
          <Form.Item
            label="姓名"
            name="name"
            rules={[
              { required: true, message: "请输入姓名" },
              { max: 64, message: "最多 64 字" },
            ]}
          >
            <Input aria-label="姓名" />
          </Form.Item>
          <Form.Item label="部门" name="department" rules={[{ max: 128, message: "最多 128 字" }]}>
            <Input aria-label="部门" placeholder="留空表示不填" />
          </Form.Item>
          <Form.Item
            label="数据范围"
            name="data_scope_mode"
            rules={[{ required: true, message: "请选择数据范围" }]}
            extra="决定该账号在带行级过滤的报表里能看到哪些组织的数据"
          >
            <Select
              aria-label="数据范围"
              options={[
                { value: "all", label: "全部数据" },
                { value: "custom", label: "指定范围" },
              ]}
            />
          </Form.Item>
          {attrScopeMode === "custom" ? (
            <Form.Item
              label="组织编码"
              name="data_scope_codes"
              rules={[{ required: true, message: "请填写组织编码" }]}
              extra="多个用英文逗号分隔"
            >
              <Input aria-label="组织编码" placeholder="如 ORG01,ORG02" />
            </Form.Item>
          ) : (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message="选「全部数据」时能看到所有组织的数据；人力、业绩等敏感报表请改用「指定范围」。"
            />
          )}
          <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
            角色不在此改，在表格内直接调整；密码用「重置密码」。
          </Typography.Paragraph>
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
          可见范围按用户属性判定（角色、部门、工号、姓名）。姓名可能重名，给具体人员授权请优先用工号。
        </Typography.Paragraph>
        <Space direction="vertical" style={{ width: "100%" }}>
          <Select
            style={{ width: "100%" }}
            aria-label="可见类型"
            value={scope}
            onChange={(value) => setScope(value)}
            options={[
              { value: "all", label: "全员可见" },
              { value: "roles", label: "指定角色" },
              { value: "departments", label: "指定部门" },
              { value: "employee_ids", label: "指定工号" },
              { value: "names", label: "指定姓名" },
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
