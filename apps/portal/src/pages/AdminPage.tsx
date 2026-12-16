/**
 * 管理页：用户角色与属性、报表可见范围、审计流水（仅 admin 可进）。
 */
import {
  App,
  Button,
  Checkbox,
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
import { useCallback, useEffect, useMemo, useState } from "react";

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
import { PageShell } from "../components/PageShell";
import { StatusTag } from "../components/StatusTag";
import { TimeText } from "../components/TimeText";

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

/** 数据资产：表清单同步、按业务域筛选、批量打标签；tags[0] 是业务域 code */
function DataAssetsTab() {
  const { message } = App.useApp();
  const [domains, setDomains] = useState<DomainOption[]>([]);
  const [items, setItems] = useState<DataAssetItem[]>([]);
  const [keyword, setKeyword] = useState("");
  const [domainFilter, setDomainFilter] = useState("all");
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [tagTargets, setTagTargets] = useState<DataAssetItem[] | null>(null);
  const [tagDomain, setTagDomain] = useState<string | undefined>(undefined);
  const [extraTags, setExtraTags] = useState<string[]>([]);

  const load = useCallback(
    async (domain: string, kw: string) => {
      setLoading(true);
      try {
        const data = await api.adminDataAssets({
          domain: domain === "all" ? undefined : domain,
          keyword: kw.trim() || undefined,
        });
        setItems(data.items);
        setDomains(data.domains);
      } catch (err) {
        message.error(err instanceof Error ? err.message : String(err));
      } finally {
        setLoading(false);
      }
    },
    [message],
  );

  useEffect(() => {
    void load(domainFilter, keyword);
  }, [load, domainFilter, keyword]);

  const sync = async () => {
    setSyncing(true);
    try {
      const result = await api.adminSyncDataAssets();
      message.success(
        `同步完成：共 ${result.total} 张表，新增 ${result.added}，更新 ${result.updated}，失效 ${result.inactive}`,
      );
      await load(domainFilter, keyword);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSyncing(false);
    }
  };

  const openTagging = (targets: DataAssetItem[]) => {
    if (targets.length === 0) {
      message.info("请先勾选要设置标签的数据表");
      return;
    }
    const first = targets[0];
    const existingDomain =
      first.tags[0] && domains.some((domain) => domain.code === first.tags[0])
        ? first.tags[0]
        : undefined;
    setTagDomain(existingDomain);
    setExtraTags(first.tags.slice(1));
    setTagTargets(targets);
  };

  const saveTags = async () => {
    if (!tagTargets) return;
    if (!tagDomain) {
      message.error("请选择业务域");
      return;
    }
    try {
      const tags = [tagDomain, ...extraTags.map((tag) => tag.trim()).filter(Boolean)];
      const result = await api.adminUpdateAssetTags(
        tagTargets.map((item) => ({ database: item.database, table: item.table })),
        tags,
      );
      message.success(`已更新 ${result.updated} 张表的标签`);
      setTagTargets(null);
      setSelectedKeys([]);
      await load(domainFilter, keyword);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const domainName = (code: string) => domains.find((domain) => domain.code === code)?.name ?? code;

  const filterOptions = [
    { value: "all", label: "全部业务域" },
    { value: "_untagged", label: "未打标签" },
    ...domains.map((domain) => ({ value: domain.code, label: domain.name })),
  ];

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Button type="primary" loading={syncing} onClick={() => void sync()}>
          同步表清单
        </Button>
        <Button
          disabled={selectedKeys.length === 0}
          onClick={() =>
            openTagging(
              items.filter((item) => selectedKeys.includes(`${item.database}.${item.table}`)),
            )
          }
        >
          批量打标签{selectedKeys.length ? `（${selectedKeys.length}）` : ""}
        </Button>
        <Input.Search
          allowClear
          aria-label="搜索数据表"
          placeholder="按库名、表名、注释搜索"
          style={{ width: 240 }}
          onSearch={(value) => setKeyword(value)}
        />
        <Select
          aria-label="业务域筛选"
          style={{ width: 180 }}
          value={domainFilter}
          onChange={setDomainFilter}
          options={filterOptions}
        />
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          标签第一项为业务域；维度表归「其他」；未打标签的表仅管理员可查询
        </Typography.Text>
      </Space>
      <Table<DataAssetItem>
        rowKey={(row) => `${row.database}.${row.table}`}
        size="small"
        loading={loading}
        dataSource={items}
        pagination={{ pageSize: 50, hideOnSinglePage: true }}
        rowSelection={{
          selectedRowKeys: selectedKeys,
          onChange: (keys) => setSelectedKeys(keys as string[]),
        }}
        columns={[
          { title: "库", dataIndex: "database", width: 140 },
          { title: "表", dataIndex: "table", width: 240 },
          { title: "注释", dataIndex: "comment", render: (v: string) => v || "-" },
          {
            title: "业务域",
            key: "domain",
            width: 150,
            render: (_: unknown, row) =>
              row.tags[0] ? <Tag color="blue">{domainName(row.tags[0])}</Tag> : <Tag>未打标签</Tag>,
          },
          {
            title: "其他标签",
            key: "extra_tags",
            render: (_: unknown, row) => row.tags.slice(1).map((tag) => <Tag key={tag}>{tag}</Tag>),
          },
          {
            title: "状态",
            dataIndex: "active",
            width: 90,
            render: (active: boolean) =>
              active ? <Tag color="green">正常</Tag> : <Tag>已失效</Tag>,
          },
          {
            title: "操作",
            key: "actions",
            width: 90,
            render: (_: unknown, row) => (
              <Button size="small" onClick={() => openTagging([row])}>
                打标签
              </Button>
            ),
          },
        ]}
      />
      <Modal
        open={!!tagTargets}
        title={`设置标签 · ${tagTargets?.length ?? 0} 张表`}
        onCancel={() => setTagTargets(null)}
        onOk={() => void saveTags()}
        okText="保存"
      >
        <Space direction="vertical" style={{ width: "100%" }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            将覆盖所选数据表的标签；第一个标签是业务域，维度表请选「其他」。
          </Typography.Text>
          <Select
            style={{ width: "100%" }}
            aria-label="业务域"
            placeholder="选择业务域"
            value={tagDomain}
            onChange={setTagDomain}
            options={domains.map((domain) => ({ value: domain.code, label: domain.name }))}
          />
          <Select
            mode="tags"
            style={{ width: "100%" }}
            aria-label="其他标签"
            placeholder="其他标签（可选，回车添加）"
            value={extraTags}
            onChange={setExtraTags}
            options={[]}
          />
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
          { key: "assets", label: "数据资产", children: <DataAssetsTab /> },
          { key: "visibility", label: "报表可见范围", children: <VisibilityTab /> },
          { key: "audit", label: "审计日志", children: <AuditTab /> },
        ]}
      />
    </PageShell>
  );
}
