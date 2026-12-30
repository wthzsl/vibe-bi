/**
 * 管理页：用户角色与属性、报表可见范围、审计流水（仅 admin 可进）。
 */
import {
  App,
  Avatar,
  Button,
  Checkbox,
  Dropdown,
  Form,
  Input,
  Menu,
  Modal,
  Popconfirm,
  Popover,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import type { InputRef } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import {
  api,
  type AdminUser,
  type AuditFilters,
  type AuditItem,
  type AuditStats,
  type DashboardSummary,
  type DepartmentItem,
  type RoleItem,
} from "../api";
import { InfoHint } from "../components/InfoHint";
import { PageShell } from "../components/PageShell";
import { StatusTag } from "../components/StatusTag";
import { TimeText } from "../components/TimeText";
import { VisibilityModal } from "../components/VisibilityModal";
import { visibilityMeta } from "../reportVisibility";
import { AIModelsPanel } from "./AIModelsPanel";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { DataAssetsPanel } from "./DataAssetsPanel";
import { GroupsPanel } from "./GroupsPanel";
import { PerformancePanel } from "./PerformancePanel";

// 角色层级：管理 > 开发 > 查看
const ROLE_ORDER = ["admin", "developer", "viewer"];

function roleRank(code: string): number {
  const index = ROLE_ORDER.indexOf(code);
  return index === -1 ? ROLE_ORDER.length : index;
}

/** 数据权限属性值 → 选中的标签列表；缺省 / 空 / ALL 视为全选 */
function parseDataTags(raw: string | undefined, allTags: string[]): string[] {
  if (!raw || raw.trim() === "" || raw.trim().toUpperCase() === "ALL") return [...allTags];
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

const ROLE_TAG_COLOR: Record<string, string> = { admin: "purple", developer: "blue" };

// 侧栏图标用内联 SVG，不为几个图标引 @ant-design/icons 依赖
const NAV_ICON_PATHS: Record<string, ReactNode> = {
  users: (
    <>
      <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
    </>
  ),
  groups: (
    <>
      <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M19 8v6" />
      <path d="M22 11h-6" />
    </>
  ),
  visibility: (
    <>
      <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  connections: (
    <>
      <ellipse cx="12" cy="5" rx="9" ry="3" />
      <path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" />
      <path d="M3 12c0 1.66 4 3 9 3s9-1.34 9-3" />
    </>
  ),
  "ai-models": (
    <>
      <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z" />
      <path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15Z" />
    </>
  ),
  assets: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M3 10h18" />
      <path d="M9 4v16" />
    </>
  ),
  performance: <path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z" />,
  audit: (
    <>
      <rect x="5" y="3" width="14" height="18" rx="2" />
      <path d="M9 8h6" />
      <path d="M9 12h6" />
      <path d="M9 16h4" />
    </>
  ),
};

function NavIcon({ name }: { name: string }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {NAV_ICON_PATHS[name]}
    </svg>
  );
}

function MoreIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="5" cy="12" r="1.6" />
      <circle cx="12" cy="12" r="1.6" />
      <circle cx="19" cy="12" r="1.6" />
    </svg>
  );
}

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      className={`vb-admin-group-caret${open ? " vb-admin-group-caret-open" : ""}`}
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <polyline points="9 6 15 12 9 18" />
    </svg>
  );
}

function StatusCell({ status }: { status: string }) {
  const active = status === "active";
  return (
    <span className={`vb-status${active ? " vb-status-ok" : ""}`}>
      <span className="vb-status-dot" aria-hidden="true" />
      {active ? "正常" : "待激活"}
    </span>
  );
}

function UsersTab() {
  const { message, modal } = App.useApp();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [departments, setDepartments] = useState<DepartmentItem[]>([]);
  const [domains, setDomains] = useState<string[]>([]);
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [creating, setCreating] = useState(false);
  const [resetting, setResetting] = useState<AdminUser | null>(null);
  const [importing, setImporting] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [userPage, setUserPage] = useState(1);
  const [roleEditId, setRoleEditId] = useState<number | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [form] = Form.useForm<{
    employee_id: string;
    name: string;
    department?: string;
    email?: string;
    data_domains?: string[];
  }>();
  const [createForm] = Form.useForm<{
    employee_id: string;
    password: string;
    name?: string;
    department?: string;
    role: string;
  }>();
  const [resetForm] = Form.useForm<{ password: string }>();
  const watchedTags = Form.useWatch("data_domains", form);

  const reload = useCallback(async () => {
    const [nextUsers, nextRoles, nextDepartments, nextTags] = await Promise.all([
      api.adminUsers(),
      api.adminRoles(),
      api.adminDepartments(),
      api.adminAssetTags(),
    ]);
    setUsers(nextUsers);
    setRoles(nextRoles);
    setDepartments(nextDepartments);
    setDomains(nextTags);
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const changeRoles = async (user: AdminUser, role: string) => {
    setRoleEditId(null);
    try {
      await api.adminUpdateRole(user.id, role);
      message.success(`已更新 ${user.name} 的角色`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  /** 属性表单保存：账号/姓名/部门走 PATCH，属性里只更新账号/邮箱/数据权限，其余键原样保留 */
  const saveAttributes = async () => {
    if (!editing) return;
    try {
      const values = await form.validateFields();
      const selectedTags = values.data_domains ?? [];
      if (selectedTags.length === 0) {
        message.error("数据权限至少选择一个标签");
        return;
      }
      const employee_id = values.employee_id.trim();
      await api.adminUpdateUser(editing.id, {
        name: values.name.trim(),
        department: (values.department ?? "").trim(),
        employee_id,
      });
      const attrs: Record<string, string> = { ...(editing.attributes ?? {}), employee_id };
      const email = (values.email ?? "").trim();
      if (email) {
        attrs.email = email;
      } else {
        delete attrs.email;
      }
      attrs.data_domains = selectedTags.length === domains.length ? "ALL" : selectedTags.join(",");
      await api.adminUpdateAttributes(editing.id, attrs);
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

  const importWecom = async () => {
    setImporting(true);
    try {
      const result = await api.adminImportWecomUsers();
      message.success(
        `企微通讯录共 ${result.members} 人：新增 ${result.created}，已存在跳过 ${result.skipped}`,
      );
      void reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setImporting(false);
    }
  };

  const roleOptions = [...roles]
    .sort((a, b) => roleRank(a.code) - roleRank(b.code))
    .map((role) => ({ value: role.code, label: role.name }));
  const allTagsSelected = domains.length > 0 && (watchedTags?.length ?? 0) === domains.length;

  const filteredUsers = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    if (!q) return users;
    return users.filter((user) =>
      [user.name, user.attributes?.employee_id, user.department, user.attributes?.email]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(q),
    );
  }, [users, keyword]);

  const selectedUsers = useMemo(
    () => users.filter((user) => selectedIds.includes(user.id)),
    [users, selectedIds],
  );

  const roleLabel = (code: string | undefined) =>
    roleOptions.find((option) => option.value === code)?.label ?? code ?? "未分配";

  const confirmRemove = (user: AdminUser) => {
    modal.confirm({
      title: `删除用户 ${user.name}？`,
      content: "登录与令牌立即失效，其报表与分享链接保留。",
      okText: "确认删除",
      okButtonProps: { danger: true },
      onOk: () => removeUser(user),
    });
  };

  const batchChangeRole = async (role: string) => {
    try {
      for (const user of selectedUsers) {
        if (user.roles.includes(role)) continue;
        await api.adminUpdateRole(user.id, role);
      }
      message.success(`已更新 ${selectedUsers.length} 人的角色`);
      setSelectedIds([]);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const batchRemove = async () => {
    try {
      for (const user of selectedUsers) await api.adminDeleteUser(user.id);
      message.success(`已删除 ${selectedUsers.length} 个用户`);
      setSelectedIds([]);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const exportSelectedCsv = () => {
    const header = ["账号", "姓名", "部门", "邮箱", "角色"];
    const esc = (value: string) => `"${value.replace(/"/g, '""')}"`;
    const lines = [header.map(esc).join(",")];
    for (const user of selectedUsers) {
      lines.push(
        [
          user.attributes?.employee_id ?? "",
          user.name,
          user.department ?? "",
          user.attributes?.email ?? "",
          roleLabel(user.roles[0]),
        ]
          .map(esc)
          .join(","),
      );
    }
    const blob = new Blob([`\ufeff${lines.join("\r\n")}`], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "users.csv";
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <>
      <div className="vb-panel-toolbar">
        <Space size={8}>
          <Button type="primary" onClick={() => setCreating(true)}>
            新建用户
          </Button>
          <Popconfirm
            title="从企微导入全员？"
            description="已在平台的用户跳过；新增用户统一为「业务用户」，之后可逐个改角色。"
            okText="开始导入"
            onConfirm={() => void importWecom()}
          >
            <Button loading={importing}>从企微导入全员</Button>
          </Popconfirm>
          <InfoHint
            text="用户由管理员创建；每人一个角色，权限从高到低：管理 > 开发 > 查看。"
            ariaLabel="用户规则说明"
          />
        </Space>
        <Space size={10}>
          <span className="vb-panel-count">共 {filteredUsers.length} 人</span>
          <Input.Search
            allowClear
            placeholder="搜索姓名 / 账号 / 部门 / 邮箱"
            aria-label="搜索用户"
            style={{ width: 260 }}
            value={keyword}
            onChange={(event) => {
              setKeyword(event.target.value);
              setUserPage(1);
              setSelectedIds([]);
            }}
          />
        </Space>
      </div>
      {selectedIds.length > 0 ? (
        <div className="vb-batch-bar">
          <span>已选 {selectedIds.length} 人</span>
          <Select<string>
            size="small"
            placeholder="批量改角色"
            aria-label="批量改角色"
            style={{ width: 132 }}
            options={roleOptions}
            onChange={(role) => void batchChangeRole(role)}
          />
          <Button size="small" type="text" onClick={exportSelectedCsv}>
            导出 CSV
          </Button>
          <Popconfirm
            title={`删除选中的 ${selectedIds.length} 个用户？`}
            description="登录与令牌立即失效，其报表与分享链接保留。"
            okText="确认删除"
            okButtonProps={{ danger: true }}
            onConfirm={() => void batchRemove()}
          >
            <Button size="small" type="text" danger>
              批量删除
            </Button>
          </Popconfirm>
          <Button size="small" type="text" onClick={() => setSelectedIds([])}>
            取消选择
          </Button>
        </div>
      ) : null}
      <Table<AdminUser>
        rowKey="id"
        size="small"
        dataSource={filteredUsers}
        rowSelection={{
          selectedRowKeys: selectedIds,
          onChange: (keys) => setSelectedIds(keys.map(Number)),
          columnWidth: 40,
        }}
        pagination={
          filteredUsers.length > 20
            ? {
                current: userPage,
                pageSize: 20,
                showSizeChanger: false,
                onChange: setUserPage,
              }
            : false
        }
        columns={[
          {
            title: "用户",
            key: "user",
            render: (_: unknown, row) => {
              const account = row.attributes?.employee_id;
              return (
                <div className="vb-user-cell">
                  <Avatar
                    size={30}
                    style={{ background: "var(--vb-brand)", fontSize: 13, flexShrink: 0 }}
                  >
                    {row.name?.trim().slice(0, 1) ?? "?"}
                  </Avatar>
                  <div className="vb-user-cell-text">
                    <span className="vb-user-cell-name">{row.name}</span>
                    <span className="vb-user-cell-sub">{account ?? "未绑定"}</span>
                  </div>
                </div>
              );
            },
          },
          {
            title: "部门",
            dataIndex: "department",
            width: 110,
            ellipsis: true,
            render: (value: string | null) => value ?? <span className="vb-cell-muted">—</span>,
          },
          {
            title: "邮箱",
            key: "email",
            width: 140,
            ellipsis: true,
            render: (_: unknown, row) =>
              row.attributes?.email ?? <span className="vb-cell-muted">未绑定</span>,
          },
          {
            title: "角色",
            key: "roles",
            width: 104,
            render: (_: unknown, row) => {
              const currentRole = row.roles[0];
              return (
                <Popover
                  open={roleEditId === row.id}
                  onOpenChange={(open) => setRoleEditId(open ? row.id : null)}
                  trigger="click"
                  title="修改角色"
                  content={
                    <Menu
                      mode="vertical"
                      className="vb-role-menu"
                      selectedKeys={currentRole ? [currentRole] : []}
                      onClick={({ key }) => void changeRoles(row, key)}
                      items={roleOptions.map((option) => ({
                        key: option.value,
                        label: option.label,
                      }))}
                      style={{ minWidth: 140, borderInlineEnd: "none" }}
                    />
                  }
                >
                  <span className="vb-role-trigger" aria-label={`${row.name} 角色`}>
                    {currentRole ? (
                      <Tag
                        bordered={false}
                        color={ROLE_TAG_COLOR[currentRole]}
                        className="vb-role-badge"
                      >
                        {roleLabel(currentRole)}
                      </Tag>
                    ) : (
                      <span className="vb-cell-muted">未分配</span>
                    )}
                  </span>
                </Popover>
              );
            },
          },
          {
            title: "状态",
            dataIndex: "status",
            width: 76,
            render: (value: string) => <StatusCell status={value} />,
          },
          {
            title: "操作",
            key: "actions",
            width: 84,
            render: (_: unknown, row) => (
              <Space size={0}>
                <Button type="link" size="small" onClick={() => setEditing(row)}>
                  属性
                </Button>
                <Dropdown
                  trigger={["click"]}
                  menu={{
                    items: [
                      { key: "reset", label: "重置密码" },
                      { type: "divider" },
                      { key: "delete", label: "删除用户", danger: true },
                    ],
                    onClick: ({ key }) => {
                      if (key === "reset") setResetting(row);
                      if (key === "delete") confirmRemove(row);
                    },
                  }}
                >
                  <Button
                    type="text"
                    size="small"
                    aria-label={`${row.name} 更多操作`}
                    icon={<MoreIcon />}
                  />
                </Dropdown>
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
          initialValues={{ role: "viewer" }}
          preserve={false}
        >
          <Form.Item
            label="账号"
            name="employee_id"
            rules={[
              { required: true, message: "请输入账号" },
              { max: 64, message: "最多 64 字" },
            ]}
            extra="账号即登录名，也用于按人做行级过滤"
          >
            <Input aria-label="账号" placeholder="如 EMP001" autoComplete="off" />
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
            <Input aria-label="姓名" placeholder="默认与账号相同" />
          </Form.Item>
          <Form.Item label="部门" name="department">
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              aria-label="部门"
              placeholder={departments.length ? "请选择部门" : "还没有部门数据"}
              options={departments.map((dept) => ({ value: dept.name, label: dept.name }))}
            />
          </Form.Item>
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
            email: editing?.attributes?.email ?? "",
            data_domains: parseDataTags(editing?.attributes?.data_domains, domains),
          }}
        >
          <Form.Item
            label="账号"
            name="employee_id"
            rules={[
              { required: true, message: "请输入账号" },
              { max: 64, message: "最多 64 字" },
            ]}
            extra="账号即登录名，改动后需用新账号登录；也用于按人做行级过滤"
          >
            <Input aria-label="账号" placeholder="如 EMP001" autoComplete="off" />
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
          <Form.Item label="部门" name="department">
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              aria-label="部门"
              placeholder={departments.length ? "请选择部门" : "还没有部门数据"}
              options={departments.map((dept) => ({ value: dept.name, label: dept.name }))}
            />
          </Form.Item>
          <Form.Item
            label="邮箱"
            name="email"
            rules={[
              { type: "email", message: "邮箱格式不正确" },
              { max: 128, message: "最多 128 字" },
            ]}
            extra="企微不返回邮箱时留空；也可手工填写"
          >
            <Input aria-label="邮箱" placeholder="可留空" autoComplete="off" />
          </Form.Item>
          <Form.Item
            label="数据权限"
            name="data_domains"
            rules={[{ required: true, message: "请至少选择一个标签" }]}
            extra="可访问带这些标签的数据资产；未打标签的表仅管理员可用，查看者不受此限制"
          >
            <Select
              mode="tags"
              aria-label="数据权限"
              placeholder="选择或输入标签"
              optionFilterProp="label"
              options={domains.map((tag) => ({ value: tag, label: tag }))}
            />
          </Form.Item>
          <div style={{ marginTop: -16, marginBottom: 16 }}>
            <Checkbox
              checked={allTagsSelected}
              onChange={(event) =>
                form.setFieldValue("data_domains", event.target.checked ? domains : [])
              }
            >
              全选
            </Checkbox>
          </div>
          <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
            角色不在此改，在表格内直接调整；密码用「重置密码」。
          </Typography.Paragraph>
        </Form>
      </Modal>
    </>
  );
}

const AUDIT_CATEGORY_LABELS: Record<string, string> = {
  report: "报表",
  account: "账号与部门",
  login: "登录",
  token: "令牌",
  dev: "开发工具",
  other: "其他",
};

const AUDIT_CATEGORY_OPTIONS = [
  { value: "all", label: "全部类别" },
  { value: "report", label: "报表" },
  { value: "account", label: "账号与部门" },
  { value: "login", label: "登录" },
  { value: "token", label: "令牌" },
  { value: "dev", label: "开发工具" },
];

const AUDIT_RANGE_OPTIONS = [
  { value: 7, label: "近 7 天" },
  { value: 30, label: "近 30 天" },
  { value: 90, label: "近 90 天" },
  { value: 0, label: "全部时间" },
];

const AUDIT_PAGE_SIZE = 20;

function AuditStatsPanel({ stats }: { stats: AuditStats }) {
  const maxDay = Math.max(1, ...stats.by_day.map((day) => day.count));
  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Space size={8} align="baseline">
        <Typography.Text strong style={{ fontSize: 20 }}>
          {stats.total}
        </Typography.Text>
        <Typography.Text type="secondary">条记录（按当前筛选条件统计）</Typography.Text>
      </Space>
      <Space size={[24, 12]} wrap align="start">
        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            按类别
          </Typography.Text>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
            {stats.by_category.length === 0 ? (
              <Typography.Text type="secondary">暂无</Typography.Text>
            ) : (
              stats.by_category.map((item) => (
                <Tag key={item.category}>
                  {AUDIT_CATEGORY_LABELS[item.category] ?? item.category} {item.count}
                </Tag>
              ))
            )}
          </div>
        </div>
        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            操作人 Top
          </Typography.Text>
          <div style={{ marginTop: 4 }}>
            {stats.by_user.length === 0 ? (
              <Typography.Text type="secondary">暂无</Typography.Text>
            ) : (
              stats.by_user.map((item) => (
                <span key={item.user_id ?? "system"} style={{ marginRight: 12, fontSize: 13 }}>
                  {item.name} <Typography.Text type="secondary">{item.count}</Typography.Text>
                </span>
              ))
            )}
          </div>
        </div>
        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            高频动作 Top
          </Typography.Text>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
            {stats.top_actions.length === 0 ? (
              <Typography.Text type="secondary">暂无</Typography.Text>
            ) : (
              stats.top_actions.map((item) => (
                <Tag key={item.action}>
                  {item.action} {item.count}
                </Tag>
              ))
            )}
          </div>
        </div>
      </Space>
      {stats.by_day.length > 0 ? (
        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            按天分布（悬停看具体日期与条数）
          </Typography.Text>
          <div
            style={{
              display: "flex",
              alignItems: "flex-end",
              gap: 2,
              height: 48,
              marginTop: 4,
            }}
          >
            {stats.by_day.map((day) => (
              <div
                key={day.date}
                title={`${day.date}：${day.count} 条`}
                style={{
                  flex: 1,
                  minWidth: 2,
                  maxWidth: 24,
                  height: `${Math.max(6, (day.count / maxDay) * 48)}px`,
                  background: "var(--vb-brand)",
                  borderRadius: 2,
                }}
              />
            ))}
          </div>
        </div>
      ) : null}
    </Space>
  );
}

function AuditTab() {
  const { message } = App.useApp();
  const [rows, setRows] = useState<AuditItem[]>([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState<AuditStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [rangeDays, setRangeDays] = useState(30);
  const [category, setCategory] = useState("all");
  const [userId, setUserId] = useState<number | undefined>(undefined);
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const [exporting, setExporting] = useState(false);

  const filters = useMemo<AuditFilters>(() => {
    const next: AuditFilters = {};
    if (rangeDays > 0) {
      next.start = new Date(Date.now() - rangeDays * 24 * 60 * 60 * 1000).toISOString();
    }
    if (category !== "all") next.category = category;
    if (userId !== undefined) next.user_id = userId;
    if (keyword) next.q = keyword;
    return next;
  }, [rangeDays, category, userId, keyword]);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const [listed, nextStats] = await Promise.all([
        api.adminAudit({
          ...filters,
          limit: AUDIT_PAGE_SIZE,
          offset: (page - 1) * AUDIT_PAGE_SIZE,
        }),
        api.adminAuditStats(filters),
      ]);
      setRows(listed.items);
      setTotal(listed.total);
      setStats(nextStats);
    } catch {
      message.error("审计日志加载失败，请稍后重试");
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
  }, []);

  const exportCsv = async () => {
    setExporting(true);
    try {
      const blob = await api.adminAuditExport(filters);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `audit_logs_${new Date().toISOString().slice(0, 10)}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      message.error("审计日志导出失败，请稍后重试");
    } finally {
      setExporting(false);
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space wrap>
        <Select<number>
          size="small"
          value={rangeDays}
          onChange={(value) => {
            setRangeDays(value);
            setPage(1);
          }}
          options={AUDIT_RANGE_OPTIONS}
          style={{ width: 116 }}
          aria-label="时间范围"
        />
        <Select<string>
          size="small"
          value={category}
          onChange={(value) => {
            setCategory(value);
            setPage(1);
          }}
          options={AUDIT_CATEGORY_OPTIONS}
          style={{ width: 132 }}
          aria-label="动作类别"
        />
        <Select<number>
          size="small"
          value={userId}
          onChange={(value) => {
            setUserId(value);
            setPage(1);
          }}
          options={users.map((user) => ({
            value: user.id,
            label: `${user.name}（${user.external_id}）`,
          }))}
          allowClear
          placeholder="全部操作人"
          style={{ width: 200 }}
          aria-label="操作人"
        />
        <Input.Search
          size="small"
          allowClear
          value={keywordInput}
          placeholder="搜索动作/对象/详情"
          aria-label="搜索审计日志"
          style={{ width: 240 }}
          onChange={(event) => {
            setKeywordInput(event.target.value);
            if (!event.target.value) {
              setKeyword("");
              setPage(1);
            }
          }}
          onSearch={(value) => {
            setKeyword(value.trim());
            setPage(1);
          }}
        />
        <Button
          size="small"
          onClick={() => void exportCsv()}
          loading={exporting}
          disabled={loading || total === 0}
        >
          导出 CSV
        </Button>
      </Space>
      {stats ? <AuditStatsPanel stats={stats} /> : null}
      <Table<AuditItem>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={rows}
        pagination={{
          current: page,
          pageSize: AUDIT_PAGE_SIZE,
          total,
          showSizeChanger: false,
          onChange: setPage,
        }}
        columns={[
          {
            title: "时间",
            dataIndex: "created_at",
            width: 200,
            render: (value: string | null) => <TimeText value={value} />,
          },
          { title: "动作", dataIndex: "action", render: (v: string) => <Tag>{v}</Tag> },
          { title: "对象", dataIndex: "target" },
          { title: "操作人 ID", dataIndex: "user_id", width: 100 },
          { title: "详情", dataIndex: "detail" },
        ]}
      />
    </Space>
  );
}

function VisibilityTab() {
  const [items, setItems] = useState<DashboardSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<DashboardSummary | null>(null);
  const closeEditing = useCallback(() => setEditing(null), []);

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
            key: "visibility",
            render: (_: unknown, row) => {
              const meta = visibilityMeta(row);
              return <StatusTag tone={meta.tone}>{meta.text}</StatusTag>;
            },
          },
          {
            title: "操作",
            key: "action",
            render: (_: unknown, row) => (
              <Button size="small" onClick={() => setEditing(row)}>
                配置
              </Button>
            ),
          },
        ]}
      />
      <VisibilityModal
        reportKey={editing?.report_key ?? ""}
        reportName={editing?.name ?? ""}
        open={editing !== null}
        onClose={closeEditing}
        onSaved={reload}
      />
    </>
  );
}

const ADMIN_MENU_GROUPS: { label: string; items: { key: string; label: string }[] }[] = [
  {
    label: "账号与权限",
    items: [
      { key: "users", label: "用户管理" },
      { key: "groups", label: "用户组管理" },
      { key: "visibility", label: "报表可见范围" },
    ],
  },
  {
    label: "数据与模型",
    items: [
      { key: "connections", label: "数据连接" },
      { key: "ai-models", label: "AI 模型" },
      { key: "assets", label: "数据资产" },
    ],
  },
  {
    label: "运行与审计",
    items: [
      { key: "performance", label: "性能管理" },
      { key: "audit", label: "审计日志" },
    ],
  },
];

function AdminSection({ section }: { section: string }) {
  if (section === "groups") return <GroupsPanel />;
  if (section === "connections") return <ConnectionsPanel />;
  if (section === "ai-models") return <AIModelsPanel />;
  if (section === "performance") return <PerformancePanel />;
  if (section === "assets") return <DataAssetsPanel />;
  if (section === "visibility") return <VisibilityTab />;
  if (section === "audit") return <AuditTab />;
  return <UsersTab />;
}

const ADMIN_SECTION_META: Record<string, { group: string; label: string }> = Object.fromEntries(
  ADMIN_MENU_GROUPS.flatMap((group) =>
    group.items.map((item) => [item.key, { group: group.label, label: item.label }]),
  ),
);

export function AdminPage() {
  const [section, setSection] = useState("users");
  // 首次进入/刷新只展开当前项所在分组，其余默认折叠
  const [expandedGroups, setExpandedGroups] = useState<string[]>(() => {
    const group = ADMIN_SECTION_META.users?.group;
    return group ? [group] : [];
  });
  const [filter, setFilter] = useState("");
  const filterRef = useRef<InputRef>(null);
  const meta = ADMIN_SECTION_META[section];
  const query = filter.trim().toLowerCase();

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)
      ) {
        return;
      }
      event.preventDefault();
      filterRef.current?.focus();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const visibleGroups = useMemo(() => {
    if (!query) return ADMIN_MENU_GROUPS;
    return ADMIN_MENU_GROUPS.map((group) => {
      // 命中子项时只留命中项；只命中分组名才展开整组
      const matchedItems = group.items.filter((item) => item.label.toLowerCase().includes(query));
      if (matchedItems.length > 0) return { ...group, items: matchedItems };
      if (group.label.toLowerCase().includes(query)) return group;
      return { ...group, items: [] };
    }).filter((group) => group.items.length > 0);
  }, [query]);

  const toggleGroup = (label: string) => {
    setExpandedGroups((current) =>
      current.includes(label) ? current.filter((item) => item !== label) : [...current, label],
    );
  };

  return (
    <PageShell>
      <div style={{ display: "flex", alignItems: "flex-start", gap: 20 }}>
        <div style={{ width: 208, flexShrink: 0, position: "sticky", top: 72 }}>
          <Input
            ref={filterRef}
            size="small"
            allowClear
            aria-label="筛选功能"
            placeholder="筛选功能（/）"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            style={{ marginBottom: 8 }}
          />
          <nav className="vb-admin-nav" aria-label="管理导航">
            {visibleGroups.length === 0 ? (
              <div className="vb-admin-nav-empty">没有匹配的功能</div>
            ) : (
              visibleGroups.map((group) => {
                const open = query !== "" || expandedGroups.includes(group.label);
                const hasActive = group.items.some((item) => item.key === section);
                return (
                  <div className="vb-admin-group" key={group.label}>
                    <Tooltip
                      title={!open ? group.items.map((item) => item.label).join(" · ") : undefined}
                      placement="right"
                      mouseEnterDelay={0.15}
                    >
                      <button
                        type="button"
                        className={`vb-admin-group-title${!open && hasActive ? " vb-admin-group-title-active" : ""}`}
                        aria-expanded={open}
                        onClick={() => {
                          if (query === "") toggleGroup(group.label);
                        }}
                      >
                        <ChevronIcon open={open} />
                        <span className="vb-admin-group-name">{group.label}</span>
                        {!open && hasActive ? (
                          <span className="vb-admin-group-dot" aria-hidden="true" />
                        ) : null}
                        <span className="vb-admin-group-count">{group.items.length}</span>
                      </button>
                    </Tooltip>
                    {open ? (
                      <div className="vb-admin-group-items">
                        {group.items.map((item) => {
                          const active = item.key === section;
                          return (
                            <button
                              type="button"
                              key={item.key}
                              className={`vb-admin-nav-item${active ? " vb-admin-nav-item-active" : ""}`}
                              aria-current={active ? "page" : undefined}
                              onClick={() => setSection(item.key)}
                            >
                              <NavIcon name={item.key} />
                              <span className="vb-admin-nav-label">{item.label}</span>
                            </button>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                );
              })
            )}
          </nav>
        </div>
        <div className="vb-admin-panel">
          <div className="vb-admin-crumbs">
            <span>平台管理</span>
            <span className="vb-admin-crumb-sep">/</span>
            <span>{meta?.group}</span>
            <span className="vb-admin-crumb-sep">/</span>
            <span className="vb-admin-crumb-current">{meta?.label}</span>
          </div>
          <AdminSection section={section} />
        </div>
      </div>
    </PageShell>
  );
}
