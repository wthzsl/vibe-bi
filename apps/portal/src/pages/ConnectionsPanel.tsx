/**
 * 数据连接管理（仅 admin）：增删改、启停、设默认、测试连接。
 * SQL 通过连接名绑定到连接；密码只写不读，编辑时留空表示不修改。
 */
import {
  App,
  Button,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Typography,
} from "antd";
import { useCallback, useEffect, useState } from "react";

import { api, type DataConnectionItem } from "../api";
import { StatusTag } from "../components/StatusTag";
import { SPACE } from "../theme/layout";

const TYPE_LABEL: Record<DataConnectionItem["type"], string> = {
  doris: "Doris",
  oracle: "Oracle",
};

const DEFAULT_PORT: Record<DataConnectionItem["type"], number> = {
  doris: 9030,
  oracle: 1521,
};

interface ConnectionFormValues {
  name: string;
  type: DataConnectionItem["type"];
  host: string;
  port?: number | null;
  database: string;
  username: string;
  password?: string;
  is_default: boolean;
  enabled: boolean;
}

export function ConnectionsPanel() {
  const { message } = App.useApp();
  const [items, setItems] = useState<DataConnectionItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<DataConnectionItem | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [probing, setProbing] = useState(false);
  const [testingId, setTestingId] = useState<number | null>(null);
  const [form] = Form.useForm<ConnectionFormValues>();
  const watchType = Form.useWatch("type", form);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.adminConnections();
      setItems(data.items);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      type: "doris",
      port: DEFAULT_PORT.doris,
      password: "",
      is_default: items.length === 0,
      enabled: true,
    });
    setModalOpen(true);
  };

  const openEdit = (row: DataConnectionItem) => {
    setEditing(row);
    form.resetFields();
    form.setFieldsValue({
      name: row.name,
      type: row.type,
      host: row.host,
      port: row.port,
      database: row.database,
      username: row.username,
      password: "",
      is_default: row.is_default,
      enabled: row.enabled,
    });
    setModalOpen(true);
  };

  const save = async () => {
    let values: ConnectionFormValues;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    setSaving(true);
    try {
      const port = values.port ? values.port : undefined;
      if (editing) {
        await api.adminUpdateConnection(editing.id, {
          host: values.host.trim(),
          port,
          database: values.database.trim(),
          username: values.username.trim(),
          password: values.password ? values.password : undefined,
          is_default: values.is_default,
          enabled: values.enabled,
        });
        message.success(`已更新数据连接 ${editing.name}`);
      } else {
        await api.adminCreateConnection({
          name: values.name.trim(),
          type: values.type,
          host: values.host.trim(),
          port,
          database: values.database.trim(),
          username: values.username.trim(),
          password: values.password ?? "",
          is_default: values.is_default,
          enabled: values.enabled,
        });
        message.success(`已新建数据连接 ${values.name.trim()}`);
      }
      setModalOpen(false);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const probe = async () => {
    let values: ConnectionFormValues;
    try {
      values = await form.validateFields(["type", "host", "port", "database", "username"]);
    } catch {
      return;
    }
    setProbing(true);
    try {
      const result = await api.adminProbeConnection({
        connection_id: editing?.id,
        type: values.type,
        host: values.host.trim(),
        port: values.port ? values.port : undefined,
        database: values.database.trim(),
        username: values.username.trim(),
        password: values.password ? values.password : undefined,
      });
      if (result.ok) message.success(result.message);
      else message.error(result.message);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setProbing(false);
    }
  };

  const test = async (row: DataConnectionItem) => {
    setTestingId(row.id);
    try {
      const result = await api.adminTestConnection(row.id);
      if (result.ok) message.success(`${row.name}：${result.message}`);
      else message.error(`${row.name}：${result.message}`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingId(null);
    }
  };

  const remove = async (row: DataConnectionItem) => {
    try {
      await api.adminDeleteConnection(row.id);
      message.success(`已删除数据连接 ${row.name}`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
      <Space wrap size={SPACE.sm}>
        <Button type="primary" onClick={openCreate}>
          新建连接
        </Button>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          报表 SQL 通过连接名绑定数据连接；不指定连接时使用默认连接。
        </Typography.Text>
      </Space>

      <Table<DataConnectionItem>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={items}
        pagination={false}
        locale={{ emptyText: "还没有数据连接，点击「新建连接」添加" }}
        columns={[
          {
            title: "连接名",
            key: "name",
            render: (_, row) => (
              <Space size={SPACE.xs}>
                <span>{row.name}</span>
                {row.is_default ? <StatusTag tone="info">默认</StatusTag> : null}
              </Space>
            ),
          },
          {
            title: "类型",
            dataIndex: "type",
            width: 88,
            render: (type: DataConnectionItem["type"]) => TYPE_LABEL[type] ?? type,
          },
          {
            title: "地址",
            key: "address",
            render: (_, row) => `${row.host}:${row.port}`,
          },
          { title: "库/服务名", dataIndex: "database" },
          { title: "用户名", dataIndex: "username" },
          {
            title: "状态",
            key: "enabled",
            width: 80,
            render: (_, row) =>
              row.enabled ? (
                <StatusTag tone="success">启用</StatusTag>
              ) : (
                <StatusTag tone="neutral">停用</StatusTag>
              ),
          },
          {
            title: "操作",
            key: "action",
            width: 200,
            render: (_, row) => (
              <Space size={SPACE.xs}>
                <Button size="small" loading={testingId === row.id} onClick={() => void test(row)}>
                  测试
                </Button>
                <Button size="small" onClick={() => openEdit(row)}>
                  编辑
                </Button>
                <Popconfirm
                  title={`删除数据连接 ${row.name}？`}
                  description="引用它的报表查询会报连接不存在"
                  disabled={row.is_default}
                  onConfirm={() => void remove(row)}
                >
                  <Button size="small" danger disabled={row.is_default}>
                    删除
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        open={modalOpen}
        title={editing ? `编辑数据连接：${editing.name}` : "新建数据连接"}
        width={560}
        onCancel={() => setModalOpen(false)}
        footer={[
          <Button
            key="probe"
            loading={probing}
            disabled={saving}
            style={{ marginRight: "auto" }}
            onClick={() => void probe()}
          >
            测试连通
          </Button>,
          <Button key="cancel" disabled={saving} onClick={() => setModalOpen(false)}>
            取消
          </Button>,
          <Button key="ok" type="primary" loading={saving} onClick={() => void save()}>
            保存
          </Button>,
        ]}
      >
        <Form form={form} layout="vertical" autoComplete="off">
          <Form.Item
            name="name"
            label="连接名"
            rules={[
              { required: true, message: "请输入连接名" },
              {
                pattern: /^[a-z][a-z0-9_]{1,31}$/,
                message: "小写字母开头，可含小写字母、数字、下划线，长度 2-32",
              },
            ]}
            extra={editing ? "连接名创建后不可修改" : "SQL 与数据资产通过连接名引用"}
          >
            <Input disabled={editing !== null} placeholder="如 oracle_hr" />
          </Form.Item>
          <Form.Item name="type" label="类型" rules={[{ required: true, message: "请选择类型" }]}>
            <Select
              disabled={editing !== null}
              options={[
                { value: "doris", label: "Doris" },
                { value: "oracle", label: "Oracle" },
              ]}
              onChange={(type: DataConnectionItem["type"]) =>
                form.setFieldValue("port", DEFAULT_PORT[type])
              }
            />
          </Form.Item>
          <Form.Item
            name="host"
            label="主机地址"
            rules={[{ required: true, message: "请输入主机地址" }]}
          >
            <Input placeholder="如 10.0.0.1（Doris 可填多个 FE，用逗号分隔）" />
          </Form.Item>
          <Form.Item
            name="port"
            label="端口"
            rules={[{ required: true, message: "请输入端口" }]}
            extra={`${watchType === "oracle" ? "Oracle" : "Doris"} 默认端口 ${
              DEFAULT_PORT[watchType ?? "doris"]
            }`}
          >
            <InputNumber min={1} max={65535} style={{ width: "100%" }} />
          </Form.Item>
          <Form.Item
            name="database"
            label={watchType === "oracle" ? "服务名（Service Name）" : "数据库名"}
            rules={[{ required: true, message: "请输入库名/服务名" }]}
          >
            <Input placeholder={watchType === "oracle" ? "如 ORCLPDB1" : "如 dw"} />
          </Form.Item>
          <Form.Item
            name="username"
            label="用户名"
            rules={[{ required: true, message: "请输入用户名" }]}
          >
            <Input placeholder="只读账号" />
          </Form.Item>
          <Form.Item
            name="password"
            label="密码"
            extra={editing ? "留空则保持原密码不变" : "密码加密存储，提交后不可回看"}
          >
            <Input.Password
              autoComplete="new-password"
              placeholder={editing ? "留空不修改" : "数据库密码"}
            />
          </Form.Item>
          <Space size={SPACE.lg}>
            <Form.Item name="enabled" valuePropName="checked" noStyle>
              <Checkbox>启用</Checkbox>
            </Form.Item>
            <Form.Item name="is_default" valuePropName="checked" noStyle>
              <Checkbox>设为默认连接（SQL 不指定连接时使用）</Checkbox>
            </Form.Item>
          </Space>
        </Form>
      </Modal>
    </Space>
  );
}
