/**
 * 管理页：用户角色与属性、报表可见范围、审计流水（仅 admin 可进）。
 */
import {
  App,
  Button,
  Checkbox,
  Flex,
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
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  api,
  type AdminUser,
  type AuditFilters,
  type AuditItem,
  type AuditStats,
  type DashboardSummary,
  type DataAssetItem,
  type DepartmentItem,
  type DomainOption,
  type RoleItem,
} from "../api";
import { EmptyHint } from "../components/EmptyState";
import { PageShell } from "../components/PageShell";
import { StatusTag } from "../components/StatusTag";
import { TimeText } from "../components/TimeText";
import { RADIUS, SPACE } from "../theme/layout";

// 角色层级：管理 > 开发 > 查看
const ROLE_ORDER = ["admin", "developer", "viewer"];

function roleRank(code: string): number {
  const index = ROLE_ORDER.indexOf(code);
  return index === -1 ? ROLE_ORDER.length : index;
}

/** 数据权限属性值 → 选中的业务域列表；缺省 / 空 / ALL 视为全选 */
function parseDataDomains(raw: string | undefined, allCodes: string[]): string[] {
  if (!raw || raw.trim() === "" || raw.trim().toUpperCase() === "ALL") return [...allCodes];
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
  const [domains, setDomains] = useState<DomainOption[]>([]);
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [creating, setCreating] = useState(false);
  const [resetting, setResetting] = useState<AdminUser | null>(null);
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
  const watchedDomains = Form.useWatch("data_domains", form);

  const reload = useCallback(async () => {
    const [nextUsers, nextRoles, nextDepartments, nextDomains] = await Promise.all([
      api.adminUsers(),
      api.adminRoles(),
      api.adminDepartments(),
      api.adminDomains(),
    ]);
    setUsers(nextUsers);
    setRoles(nextRoles);
    setDepartments(nextDepartments);
    setDomains(nextDomains);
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
      const selectedDomains = values.data_domains ?? [];
      if (selectedDomains.length === 0) {
        message.error("数据权限至少选择一个业务域");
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
      attrs.data_domains =
        selectedDomains.length === domains.length ? "ALL" : selectedDomains.join(",");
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

  const roleOptions = [...roles]
    .sort((a, b) => roleRank(a.code) - roleRank(b.code))
    .map((role) => ({ value: role.code, label: role.name }));
  const allDomainCodes = domains.map((domain) => domain.code);
  const allDomainsSelected = domains.length > 0 && (watchedDomains?.length ?? 0) === domains.length;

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
            data_domains: parseDataDomains(editing?.attributes?.data_domains, allDomainCodes),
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
            rules={[{ required: true, message: "请至少选择一个业务域" }]}
            extra="可访问这些业务域下的数据资产；未打标签的表仅管理员可用，查看者不受此限制"
          >
            <Select
              mode="multiple"
              aria-label="数据权限"
              placeholder="选择业务域"
              optionFilterProp="label"
              options={domains.map((domain) => ({ value: domain.code, label: domain.name }))}
            />
          </Form.Item>
          <div style={{ marginTop: -16, marginBottom: 16 }}>
            <Checkbox
              checked={allDomainsSelected}
              onChange={(event) =>
                form.setFieldValue("data_domains", event.target.checked ? allDomainCodes : [])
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
          可见范围按用户属性判定（角色、部门、账号、姓名）。姓名可能重名，给具体人员授权请优先用账号。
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
              { value: "employee_ids", label: "指定账号" },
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

interface AssetTreeRow {
  key: string;
  kind: "domain" | "database" | "table";
  domainCode?: string;
  database?: string;
  asset?: DataAssetItem;
  tableCount: number;
  untaggedCount: number;
  children?: AssetTreeRow[];
}

/** 数据资产：业务域（标签）→ 库 → 表 → 注释 分层展示，批量打标签；tags[0] 是业务域 code */
function DataAssetsTab() {
  const { message, modal } = App.useApp();
  const [domains, setDomains] = useState<DomainOption[]>([]);
  const [items, setItems] = useState<DataAssetItem[]>([]);
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [domainFilter, setDomainFilter] = useState("all");
  const [includeInactive, setIncludeInactive] = useState(false);
  const [collapsedKeys, setCollapsedKeys] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [savingTags, setSavingTags] = useState(false);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [tagTargets, setTagTargets] = useState<DataAssetItem[] | null>(null);
  const [tagDomain, setTagDomain] = useState<string | undefined>(undefined);
  const [extraTags, setExtraTags] = useState<string[]>([]);
  const requestSeq = useRef(0);

  const load = useCallback(
    async (domain: string, kw: string, withInactive: boolean) => {
      const seq = ++requestSeq.current;
      setLoading(true);
      try {
        const data = await api.adminDataAssets({
          domain: domain === "all" ? undefined : domain,
          keyword: kw.trim() || undefined,
          include_inactive: withInactive || undefined,
        });
        if (seq !== requestSeq.current) return;
        setItems(data.items);
        setDomains(data.domains);
      } catch (err) {
        if (seq === requestSeq.current) {
          message.error(err instanceof Error ? err.message : String(err));
        }
      } finally {
        if (seq === requestSeq.current) setLoading(false);
      }
    },
    [message],
  );

  useEffect(() => {
    const timer = setTimeout(() => setKeyword(keywordInput.trim()), 300);
    return () => clearTimeout(timer);
  }, [keywordInput]);

  useEffect(() => {
    setSelectedKeys([]);
    setCollapsedKeys(new Set());
    void load(domainFilter, keyword, includeInactive);
  }, [load, domainFilter, keyword, includeInactive]);

  const domainOf = useCallback(
    (asset: DataAssetItem): string | undefined =>
      asset.tags[0] && domains.some((domain) => domain.code === asset.tags[0])
        ? asset.tags[0]
        : undefined,
    [domains],
  );

  const treeRows = useMemo<AssetTreeRow[]>(() => {
    const domainOrder = [...domains.map((domain) => domain.code), "_untagged"];
    const grouped = new Map<string, Map<string, DataAssetItem[]>>();
    for (const item of items) {
      const dom = domainOf(item) ?? "_untagged";
      let dbs = grouped.get(dom);
      if (!dbs) {
        dbs = new Map();
        grouped.set(dom, dbs);
      }
      let bucket = dbs.get(item.database);
      if (!bucket) {
        bucket = [];
        dbs.set(item.database, bucket);
      }
      bucket.push(item);
    }
    const orderedDomains = [...grouped.keys()].sort((a, b) => {
      const ai = domainOrder.indexOf(a);
      const bi = domainOrder.indexOf(b);
      return (ai < 0 ? domainOrder.length : ai) - (bi < 0 ? domainOrder.length : bi);
    });
    return orderedDomains.map((dom) => {
      const dbs = grouped.get(dom)!;
      const domainCode = dom === "_untagged" ? undefined : dom;
      const flat = [...dbs.values()].flat();
      const children = [...dbs.entries()]
        .sort(([a], [b]) => a.localeCompare(b))
        .map<AssetTreeRow>(([database, assets]) => ({
          key: `db:${dom}:${database}`,
          kind: "database",
          domainCode,
          database,
          tableCount: assets.length,
          untaggedCount: assets.filter((asset) => !domainOf(asset)).length,
          children: assets.map<AssetTreeRow>((asset) => ({
            key: `${asset.database}.${asset.table}`,
            kind: "table",
            domainCode,
            database: asset.database,
            asset,
            tableCount: 1,
            untaggedCount: 0,
          })),
        }));
      return {
        key: `domain:${dom}`,
        kind: "domain",
        domainCode,
        tableCount: flat.length,
        untaggedCount: flat.filter((asset) => !domainOf(asset)).length,
        children,
      };
    });
  }, [items, domains, domainOf]);

  const allGroupKeys = useMemo(
    () => treeRows.flatMap((row) => [row.key, ...(row.children ?? []).map((db) => db.key)]),
    [treeRows],
  );
  const expandedRowKeys = allGroupKeys.filter((key) => !collapsedKeys.has(key));
  const allVisibleKeys = useMemo(
    () => items.map((item) => `${item.database}.${item.table}`),
    [items],
  );
  const selectedSet = useMemo(() => new Set(selectedKeys), [selectedKeys]);

  const leafKeysOf = (row: AssetTreeRow): string[] => {
    if (row.kind === "table") return [row.key];
    if (row.kind === "database") return (row.children ?? []).map((child) => child.key);
    return (row.children ?? []).flatMap((db) => (db.children ?? []).map((child) => child.key));
  };

  const setKeysChecked = (keys: string[], checked: boolean) => {
    setSelectedKeys((previous) => {
      if (checked) {
        const merged = new Set(previous);
        for (const key of keys) merged.add(key);
        return [...merged];
      }
      return previous.filter((key) => !keys.includes(key));
    });
  };

  const toggleGroup = (key: string, expanded: boolean) => {
    setCollapsedKeys((previous) => {
      const next = new Set(previous);
      if (expanded) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const tagMixed =
    !!tagTargets &&
    tagTargets.length > 1 &&
    (new Set(tagTargets.map((item) => domainOf(item))).size > 1 ||
      new Set(tagTargets.map((item) => JSON.stringify(item.tags.slice(1)))).size > 1);

  const untaggedCount = items.filter((item) => !domainOf(item)).length;
  const inactiveCount = items.filter((item) => !item.active).length;
  const hasFilter = domainFilter !== "all" || keyword !== "";

  const sync = async () => {
    setSyncing(true);
    try {
      const result = await api.adminSyncDataAssets();
      message.success(
        `同步完成：共 ${result.total} 张表，新增 ${result.added}，更新 ${result.updated}，失效 ${result.inactive}`,
      );
      setSelectedKeys([]);
      await load(domainFilter, keyword, includeInactive);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSyncing(false);
    }
  };

  const openTagging = (targets: DataAssetItem[]) => {
    if (targets.length === 0) return;
    const domainValues = new Set(targets.map((item) => domainOf(item)));
    const extraValues = new Set(targets.map((item) => JSON.stringify(item.tags.slice(1))));
    setTagDomain(domainValues.size === 1 ? domainOf(targets[0]) : undefined);
    setExtraTags(extraValues.size === 1 ? targets[0].tags.slice(1) : []);
    setTagTargets(targets);
  };

  const persistTags = async (targets: DataAssetItem[], tags: string[]) => {
    setSavingTags(true);
    try {
      const result = await api.adminUpdateAssetTags(
        targets.map((item) => ({ database: item.database, table: item.table })),
        tags,
      );
      message.success(
        tags.length ? `已更新 ${result.updated} 张表的标签` : `已清除 ${result.updated} 张表的标签`,
      );
      setTagTargets(null);
      setSelectedKeys([]);
      await load(domainFilter, keyword, includeInactive);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingTags(false);
    }
  };

  const saveTags = async () => {
    if (!tagTargets) return;
    if (!tagDomain) {
      message.error("请选择业务域");
      return;
    }
    const tags = [tagDomain, ...extraTags.map((tag) => tag.trim()).filter(Boolean)];
    await persistTags(tagTargets, tags);
  };

  const confirmClearTags = () => {
    if (!tagTargets) return;
    const targets = tagTargets;
    modal.confirm({
      title: `清除 ${targets.length} 张表的标签？`,
      content: "清除后这些表变为未打标签，仅管理员可查询。",
      okText: "确认清除",
      okButtonProps: { danger: true },
      onOk: () => persistTags(targets, []),
    });
  };

  const domainName = (code: string) => domains.find((domain) => domain.code === code)?.name ?? code;

  const filterOptions = [
    { value: "all", label: "全部业务域" },
    { value: "_untagged", label: "未打标签" },
    ...domains.map((domain) => ({ value: domain.code, label: domain.name })),
  ];

  const renderSelect = (row: AssetTreeRow) => {
    const keys = leafKeysOf(row);
    const checkedCount = keys.filter((key) => selectedSet.has(key)).length;
    const checked = keys.length > 0 && checkedCount === keys.length;
    const label =
      row.kind === "table"
        ? `选择 ${row.asset?.database}.${row.asset?.table}`
        : row.kind === "database"
          ? `选择库 ${row.database}`
          : `选择业务域 ${row.domainCode ? domainName(row.domainCode) : "未打标签"}`;
    return (
      <Checkbox
        aria-label={label}
        checked={checked}
        indeterminate={checkedCount > 0 && checkedCount < keys.length}
        onChange={(event) => setKeysChecked(keys, event.target.checked)}
      />
    );
  };

  return (
    <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
      <Flex justify="space-between" align="center" wrap gap={SPACE.sm}>
        <Space wrap size={SPACE.sm}>
          <Input.Search
            allowClear
            aria-label="搜索数据表"
            placeholder="搜索库名、表名、注释"
            style={{ width: 240 }}
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            onSearch={(value) => setKeyword(value.trim())}
          />
          <Select
            aria-label="业务域筛选"
            style={{ width: 180 }}
            value={domainFilter}
            onChange={setDomainFilter}
            options={filterOptions}
          />
          <Button
            type={selectedKeys.length ? "primary" : "default"}
            disabled={selectedKeys.length === 0}
            onClick={() =>
              openTagging(
                items.filter((item) => selectedKeys.includes(`${item.database}.${item.table}`)),
              )
            }
          >
            批量打标签{selectedKeys.length ? `（${selectedKeys.length}）` : ""}
          </Button>
          {selectedKeys.length > 0 ? (
            <Button type="link" size="small" onClick={() => setSelectedKeys([])}>
              取消选择
            </Button>
          ) : null}
        </Space>
        <Space wrap size={SPACE.sm}>
          <Checkbox
            checked={includeInactive}
            onChange={(event) => setIncludeInactive(event.target.checked)}
          >
            含已失效
          </Checkbox>
          <Button loading={syncing} onClick={() => void sync()}>
            同步表清单
          </Button>
        </Space>
      </Flex>
      <Flex justify="space-between" align="baseline" wrap gap={SPACE.sm}>
        <Space size={SPACE.sm} wrap>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            {hasFilter ? `筛选结果 ${items.length} 张表` : `共 ${items.length} 张表`}
            {inactiveCount > 0 ? `，其中已失效 ${inactiveCount} 张` : ""}
          </Typography.Text>
          {domainFilter === "all" && !keyword && untaggedCount > 0 ? (
            <Typography.Link style={{ fontSize: 13 }} onClick={() => setDomainFilter("_untagged")}>
              {untaggedCount} 张未打标签
            </Typography.Link>
          ) : null}
          {allGroupKeys.length > 0 ? (
            collapsedKeys.size === 0 ? (
              <Typography.Link
                style={{ fontSize: 12 }}
                onClick={() => setCollapsedKeys(new Set(allGroupKeys))}
              >
                全部收起
              </Typography.Link>
            ) : (
              <Typography.Link style={{ fontSize: 12 }} onClick={() => setCollapsedKeys(new Set())}>
                全部展开
              </Typography.Link>
            )
          ) : null}
        </Space>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          业务域（标签）→ 库 → 表 → 注释；未打标签的表仅管理员可查询
        </Typography.Text>
      </Flex>
      <Table<AssetTreeRow>
        className="vb-assets-table"
        rowKey="key"
        size="small"
        loading={loading}
        dataSource={treeRows}
        pagination={false}
        scroll={{ x: 960 }}
        rowClassName={(row) => `vb-asset-row-${row.kind}`}
        expandable={{
          expandedRowKeys,
          onExpand: (expanded, row) => toggleGroup(row.key, expanded),
          indentSize: SPACE.lg,
        }}
        locale={{
          emptyText: (
            <EmptyHint>
              {hasFilter || includeInactive
                ? "没有匹配的数据表"
                : "还没有表清单，点击右上角「同步表清单」"}
            </EmptyHint>
          ),
        }}
        columns={[
          {
            title: (
              <Space size={SPACE.sm}>
                <Checkbox
                  aria-label="全选当前表"
                  checked={
                    allVisibleKeys.length > 0 && allVisibleKeys.every((key) => selectedSet.has(key))
                  }
                  indeterminate={
                    allVisibleKeys.some((key) => selectedSet.has(key)) &&
                    !allVisibleKeys.every((key) => selectedSet.has(key))
                  }
                  onChange={(event) => setKeysChecked(allVisibleKeys, event.target.checked)}
                />
                <span>业务域 / 库 / 表</span>
              </Space>
            ),
            key: "name",
            width: 420,
            ellipsis: true,
            render: (_: unknown, row) => {
              const select = renderSelect(row);
              if (row.kind === "domain") {
                const label = row.domainCode ? domainName(row.domainCode) : "未打标签";
                return (
                  <Space size={SPACE.sm}>
                    {select}
                    <StatusTag tone={row.domainCode ? "info" : "neutral"}>{label}</StatusTag>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {row.tableCount} 张表
                      {row.domainCode && row.untaggedCount > 0
                        ? ` · ${row.untaggedCount} 张未打标签`
                        : ""}
                    </Typography.Text>
                  </Space>
                );
              }
              if (row.kind === "database") {
                return (
                  <Space size={SPACE.xs}>
                    {select}
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      库
                    </Typography.Text>
                    <Typography.Text
                      strong
                      style={{ fontFamily: "var(--vb-font-mono)", fontSize: 13 }}
                    >
                      {row.database}
                    </Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {row.tableCount} 张表
                      {row.domainCode && row.untaggedCount > 0
                        ? ` · ${row.untaggedCount} 张未打标签`
                        : ""}
                    </Typography.Text>
                  </Space>
                );
              }
              return (
                <Space size={SPACE.sm}>
                  {select}
                  <Typography.Text style={{ fontFamily: "var(--vb-font-mono)", fontSize: 13 }}>
                    {row.asset?.table}
                  </Typography.Text>
                </Space>
              );
            },
          },
          {
            title: "表注释",
            key: "comment",
            ellipsis: true,
            render: (_: unknown, row) => (row.kind === "table" ? row.asset?.comment || "-" : ""),
          },
          {
            title: "其他标签",
            key: "extra_tags",
            width: 140,
            render: (_: unknown, row) => {
              if (row.kind !== "table" || !row.asset) return "";
              const tags = row.asset.tags.slice(1);
              return tags.length > 0 ? tags.map((tag) => <Tag key={tag}>{tag}</Tag>) : "-";
            },
          },
          {
            title: "状态",
            key: "active",
            width: 86,
            render: (_: unknown, row) => {
              if (row.kind !== "table" || !row.asset) return "";
              return (
                <StatusTag tone={row.asset.active ? "success" : "neutral"}>
                  {row.asset.active ? "正常" : "已失效"}
                </StatusTag>
              );
            },
          },
          {
            title: "操作",
            key: "actions",
            width: 80,
            render: (_: unknown, row) =>
              row.kind === "table" && row.asset ? (
                <Button size="small" onClick={() => openTagging([row.asset!])}>
                  打标签
                </Button>
              ) : null,
          },
        ]}
      />
      <Modal
        open={!!tagTargets}
        title={
          tagTargets && tagTargets.length === 1
            ? `设置标签 · ${tagTargets[0].database}.${tagTargets[0].table}`
            : `批量设置标签 · ${tagTargets?.length ?? 0} 张表`
        }
        onCancel={() => setTagTargets(null)}
        footer={[
          <Button
            key="clear"
            danger
            disabled={savingTags || !tagTargets?.some((item) => item.tags.length > 0)}
            onClick={confirmClearTags}
          >
            清除标签
          </Button>,
          <Button key="cancel" disabled={savingTags} onClick={() => setTagTargets(null)}>
            取消
          </Button>,
          <Button key="ok" type="primary" loading={savingTags} onClick={() => void saveTags()}>
            保存
          </Button>,
        ]}
      >
        <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            保存后将覆盖以下 {tagTargets?.length ?? 0} 张表的标签；业务域也是标签的第一项。
          </Typography.Text>
          <div
            style={{
              maxHeight: SPACE.xxl * 4,
              overflowY: "auto",
              border: "1px solid var(--vb-border)",
              borderRadius: `${RADIUS}px`,
              padding: `${SPACE.xs}px ${SPACE.sm}px`,
              fontSize: 12,
              fontFamily: "var(--vb-font-mono)",
            }}
          >
            {(tagTargets ?? []).map((item) => (
              <div key={`${item.database}.${item.table}`}>
                {item.database}.{item.table}
              </div>
            ))}
          </div>
          {tagMixed ? (
            <Typography.Text type="warning" style={{ fontSize: 12 }}>
              所选表当前标签不一致，未自动带入原有标签；保存后将统一覆盖为本次设置。
            </Typography.Text>
          ) : null}
          <div>
            <Typography.Text style={{ fontSize: 12 }}>业务域</Typography.Text>
            <Select
              style={{ width: "100%", marginTop: SPACE.xs }}
              aria-label="业务域"
              placeholder="选择业务域"
              value={tagDomain}
              onChange={setTagDomain}
              options={domains.map((domain) => ({ value: domain.code, label: domain.name }))}
            />
          </div>
          <div>
            <Typography.Text style={{ fontSize: 12 }}>其他标签（可选）</Typography.Text>
            <Select
              mode="tags"
              style={{ width: "100%", marginTop: SPACE.xs }}
              aria-label="其他标签"
              placeholder="回车添加标签"
              value={extraTags}
              onChange={setExtraTags}
              options={[]}
            />
          </div>
        </Space>
      </Modal>
    </Space>
  );
}

export function AdminPage() {
  return (
    <PageShell>
      <Tabs
        items={[
          { key: "users", label: "用户与角色", children: <UsersTab /> },
          { key: "assets", label: "数据资产", children: <DataAssetsTab /> },
          { key: "visibility", label: "报表可见范围", children: <VisibilityTab /> },
          { key: "audit", label: "审计日志", children: <AuditTab /> },
        ]}
      />
    </PageShell>
  );
}
