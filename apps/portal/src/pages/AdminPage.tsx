/**
 * 管理页：用户角色与属性、报表可见范围、审计流水（仅 admin 可进）。
 */
import {
  App,
  Button,
  Checkbox,
  Form,
  Input,
  Menu,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";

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

function UsersTab() {
  const { message } = App.useApp();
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

  return (
    <>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          marginBottom: 12,
        }}
      >
        <Space>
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
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            用户由管理员创建；每人一个角色，权限从高到低：管理 &gt; 开发 &gt; 查看。
          </Typography.Text>
        </Space>
        <Input.Search
          allowClear
          placeholder="搜索姓名 / 账号 / 部门 / 邮箱"
          aria-label="搜索用户"
          style={{ width: 260 }}
          value={keyword}
          onChange={(event) => {
            setKeyword(event.target.value);
            setUserPage(1);
          }}
        />
      </div>
      <Table<AdminUser>
        rowKey="id"
        size="small"
        dataSource={filteredUsers}
        pagination={{
          current: userPage,
          pageSize: 20,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 人`,
          onChange: setUserPage,
        }}
        columns={[
          {
            title: "账号",
            key: "employee_id",
            render: (_: unknown, row) => row.attributes?.employee_id ?? "-",
          },
          { title: "姓名", dataIndex: "name" },
          { title: "部门", dataIndex: "department", render: (v: string | null) => v ?? "-" },
          {
            title: "邮箱",
            key: "email",
            render: (_: unknown, row) => row.attributes?.email ?? "-",
          },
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

export function AdminPage() {
  const [section, setSection] = useState("users");
  return (
    <PageShell>
      <div style={{ display: "flex", alignItems: "flex-start", gap: 24 }}>
        <Menu
          mode="inline"
          aria-label="管理导航"
          className="vb-admin-nav"
          selectedKeys={[section]}
          onClick={({ key }) => setSection(key)}
          style={{
            width: 188,
            flexShrink: 0,
            borderInlineEnd: "none",
            background: "transparent",
            position: "sticky",
            top: 72,
          }}
          items={ADMIN_MENU_GROUPS.map((group) => ({
            type: "group" as const,
            key: group.label,
            label: group.label,
            children: group.items,
          }))}
        />
        <div style={{ flex: 1, minWidth: 0 }}>
          <AdminSection section={section} />
        </div>
      </div>
    </PageShell>
  );
}
