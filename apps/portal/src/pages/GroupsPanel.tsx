/**
 * 用户组管理：把账号编成一组，报表可见范围里可直接把报表授权给整个组。
 */
import { App, Button, Form, Input, Modal, Popconfirm, Select, Space, Spin, Table } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, type AdminGroup, type UserOption } from "../api";
import { InfoHint } from "../components/InfoHint";

function optionLabel(user: UserOption): string {
  const base = `${user.name}（${user.employee_id}）`;
  return user.department ? `${base} · ${user.department}` : base;
}

export function GroupsPanel() {
  const { message } = App.useApp();
  const [groups, setGroups] = useState<AdminGroup[]>([]);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<AdminGroup | null>(null);
  const [saving, setSaving] = useState(false);
  const [selected, setSelected] = useState<UserOption[]>([]);
  const [keyword, setKeyword] = useState("");
  const [results, setResults] = useState<UserOption[]>([]);
  const [searching, setSearching] = useState(false);
  const searchSeq = useRef(0);
  const [form] = Form.useForm<{ name: string }>();

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setGroups(await api.adminGroups());
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const search = useCallback(async (term: string) => {
    const seq = ++searchSeq.current;
    setSearching(true);
    try {
      const users = await api.searchUsers(term);
      if (seq === searchSeq.current) setResults(users);
    } catch {
      if (seq === searchSeq.current) setResults([]);
    } finally {
      if (seq === searchSeq.current) setSearching(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void search(keyword);
  }, [open, keyword, search]);

  const options = useMemo(() => {
    const merged = new Map<number, UserOption>();
    for (const user of results) merged.set(user.id, user);
    for (const user of selected) if (!merged.has(user.id)) merged.set(user.id, user);
    return [...merged.values()].map((user) => ({ value: user.id, label: optionLabel(user) }));
  }, [results, selected]);

  const openCreate = () => {
    setEditing(null);
    setSelected([]);
    setKeyword("");
    setResults([]);
    setOpen(true);
  };

  const openEdit = (group: AdminGroup) => {
    setEditing(group);
    setSelected(group.members);
    setKeyword("");
    setResults([]);
    setOpen(true);
  };

  const save = async () => {
    try {
      const values = await form.validateFields();
      setSaving(true);
      const payload = { name: values.name.trim(), user_ids: selected.map((user) => user.id) };
      if (editing) {
        await api.adminUpdateGroup(editing.id, payload);
      } else {
        await api.adminCreateGroup(payload);
      }
      message.success(editing ? `已保存用户组 ${payload.name}` : `已创建用户组 ${payload.name}`);
      setOpen(false);
      await reload();
    } catch (err) {
      // 表单校验失败抛的是 errorFields 对象，不是 Error，静默让表单项自己标红
      if (err instanceof Error) message.error(err.message);
    } finally {
      setSaving(false);
    }
  };

  const remove = async (group: AdminGroup) => {
    try {
      await api.adminDeleteGroup(group.id);
      message.success(`已删除用户组 ${group.name}`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <div className="vb-panel-toolbar">
        <Space size={8}>
          <Button type="primary" onClick={openCreate}>
            新建用户组
          </Button>
          <InfoHint
            text="把多个用户编成一组；在报表可见范围里选择用户组，全组成员一次授权。"
            ariaLabel="用户组说明"
          />
        </Space>
        <span className="vb-panel-count">共 {groups.length} 组</span>
      </div>
      <Table<AdminGroup>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={groups}
        pagination={
          groups.length > 20
            ? { pageSize: 20, showSizeChanger: false, hideOnSinglePage: true }
            : false
        }
        columns={[
          { title: "用户组", dataIndex: "name" },
          { title: "人数", dataIndex: "member_count", width: 80 },
          {
            title: "成员",
            key: "members",
            render: (_: unknown, row) =>
              row.members.length === 0 ? (
                <span className="vb-cell-muted">未绑定</span>
              ) : (
                row.members.map((user) => user.name).join("、")
              ),
          },
          {
            title: "操作",
            key: "actions",
            width: 120,
            render: (_: unknown, row) => (
              <Space size={0}>
                <Button type="link" size="small" onClick={() => openEdit(row)}>
                  编辑
                </Button>
                <Popconfirm
                  title={`删除用户组 ${row.name}？`}
                  description="已把该组设为可见范围的报表会一并收回这项授权。"
                  okText="确认删除"
                  okButtonProps={{ danger: true }}
                  onConfirm={() => void remove(row)}
                >
                  <Button type="link" size="small" danger>
                    删除
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={open}
        title={editing ? `编辑用户组 · ${editing.name}` : "新建用户组"}
        onCancel={() => setOpen(false)}
        onOk={() => void save()}
        okText={editing ? "保存" : "创建"}
        confirmLoading={saving}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          preserve={false}
          initialValues={{ name: editing?.name ?? "" }}
        >
          <Form.Item
            label="用户组名称"
            name="name"
            rules={[
              { required: true, message: "请输入用户组名称" },
              { max: 128, message: "最多 128 字" },
            ]}
          >
            <Input aria-label="用户组名称" placeholder="如 示例用户组" autoComplete="off" />
          </Form.Item>
          <Form.Item label="成员" extra="成员变动立即对该组授权的报表生效">
            <Select
              mode="multiple"
              showSearch
              filterOption={false}
              aria-label="用户组成员"
              placeholder="搜索姓名、工号或部门"
              style={{ width: "100%" }}
              value={selected.map((user) => user.id)}
              options={options}
              loading={searching}
              searchValue={keyword}
              onSearch={setKeyword}
              onChange={(values: number[]) => {
                const byId = new Map<number, UserOption>();
                for (const user of [...selected, ...results]) byId.set(user.id, user);
                setSelected(
                  values
                    .map((value) => byId.get(value))
                    .filter((user): user is UserOption => user !== undefined),
                );
              }}
              notFoundContent={searching ? <Spin size="small" /> : "没有匹配的用户"}
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
