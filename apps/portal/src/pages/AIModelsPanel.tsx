/**
 * AI 模型管理（仅 admin）：增删改、启停、设默认、测试连通。
 * 调用 OpenAI 兼容接口（本地 Ollama / vLLM 与云端服务通用），AI 点评使用默认模型；
 * 密钥只写不读，编辑时留空表示不修改。
 */
import {
  App,
  Button,
  Checkbox,
  Form,
  Input,
  Modal,
  Popconfirm,
  Space,
  Table,
  Typography,
} from "antd";
import { useCallback, useEffect, useState } from "react";

import { api, type AiModelItem } from "../api";
import { StatusTag } from "../components/StatusTag";
import { SPACE } from "../theme/layout";

interface AiModelFormValues {
  name: string;
  base_url: string;
  model: string;
  api_key?: string;
  is_default: boolean;
  enabled: boolean;
}

export function AIModelsPanel() {
  const { message } = App.useApp();
  const [items, setItems] = useState<AiModelItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<AiModelItem | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [probing, setProbing] = useState(false);
  const [testingId, setTestingId] = useState<number | null>(null);
  const [form] = Form.useForm<AiModelFormValues>();

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.adminAiModels();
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
      base_url: "",
      model: "",
      api_key: "",
      is_default: items.length === 0,
      enabled: true,
    });
    setModalOpen(true);
  };

  const openEdit = (row: AiModelItem) => {
    setEditing(row);
    form.resetFields();
    form.setFieldsValue({
      name: row.name,
      base_url: row.base_url,
      model: row.model,
      api_key: "",
      is_default: row.is_default,
      enabled: row.enabled,
    });
    setModalOpen(true);
  };

  const save = async () => {
    let values: AiModelFormValues;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    setSaving(true);
    try {
      if (editing) {
        await api.adminUpdateAiModel(editing.id, {
          name: values.name.trim(),
          base_url: values.base_url.trim(),
          model: values.model.trim(),
          api_key: values.api_key ? values.api_key : undefined,
          is_default: values.is_default,
          enabled: values.enabled,
        });
        message.success(`已更新 AI 模型 ${values.name.trim()}`);
      } else {
        await api.adminCreateAiModel({
          name: values.name.trim(),
          base_url: values.base_url.trim(),
          model: values.model.trim(),
          api_key: values.api_key ?? "",
          is_default: values.is_default,
          enabled: values.enabled,
        });
        message.success(`已新建 AI 模型 ${values.name.trim()}`);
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
    let values: AiModelFormValues;
    try {
      values = await form.validateFields(["base_url", "model"]);
    } catch {
      return;
    }
    setProbing(true);
    try {
      const result = await api.adminProbeAiModel({
        model_id: editing?.id,
        base_url: values.base_url.trim(),
        model: values.model.trim(),
        api_key: values.api_key ? values.api_key : undefined,
      });
      if (result.ok) message.success(result.message);
      else message.error(result.message);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setProbing(false);
    }
  };

  const test = async (row: AiModelItem) => {
    setTestingId(row.id);
    try {
      const result = await api.adminTestAiModel(row.id);
      if (result.ok) message.success(`${row.name}：${result.message}`);
      else message.error(`${row.name}：${result.message}`);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingId(null);
    }
  };

  const remove = async (row: AiModelItem) => {
    try {
      await api.adminDeleteAiModel(row.id);
      message.success(`已删除 AI 模型 ${row.name}`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
      <Space wrap size={SPACE.sm}>
        <Button type="primary" onClick={openCreate}>
          新建模型
        </Button>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          报表现有「AI 点评」使用默认且启用的模型；接口需兼容 OpenAI（本地 Ollama / vLLM 等）。
        </Typography.Text>
      </Space>

      <Table<AiModelItem>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={items}
        pagination={false}
        locale={{ emptyText: "还没有 AI 模型，点击「新建模型」添加" }}
        columns={[
          {
            title: "名称",
            key: "name",
            render: (_, row) => (
              <Space size={SPACE.xs}>
                <span>{row.name}</span>
                {row.is_default ? <StatusTag tone="info">默认</StatusTag> : null}
              </Space>
            ),
          },
          { title: "接口地址", dataIndex: "base_url" },
          { title: "模型", dataIndex: "model" },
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
                  title={`删除 AI 模型 ${row.name}？`}
                  description="删除后若没有可用默认模型，报表 AI 点评将不可用"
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
        title={editing ? `编辑 AI 模型：${editing.name}` : "新建 AI 模型"}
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
            label="名称"
            rules={[
              { required: true, message: "请输入名称" },
              { max: 64, message: "最多 64 个字符" },
            ]}
            extra="仅用于在管理页识别这套配置"
          >
            <Input placeholder="如 local-qwen" />
          </Form.Item>
          <Form.Item
            name="base_url"
            label="接口地址"
            rules={[
              { required: true, message: "请输入接口地址" },
              {
                pattern: /^https?:\/\/\S+$/,
                message: "需以 http:// 或 https:// 开头",
              },
            ]}
            extra="OpenAI 兼容接口地址，平台自动拼接 /chat/completions（粘完整 /chat/completions 地址也可）；Ollama 示例 http://127.0.0.1:11434/v1"
          >
            <Input placeholder="http://127.0.0.1:11434/v1" />
          </Form.Item>
          <Form.Item
            name="model"
            label="模型名"
            rules={[{ required: true, message: "请输入模型名" }]}
            extra="与模型服务里的名称一致，如 qwen2.5:7b"
          >
            <Input placeholder="qwen2.5:7b" />
          </Form.Item>
          <Form.Item
            name="api_key"
            label="密钥"
            extra={
              editing ? "留空则保持原密钥不变" : "本地模型通常不需要密钥，可留空；密钥加密存储"
            }
          >
            <Input.Password
              autoComplete="new-password"
              placeholder={editing ? "留空不修改" : "可选，API Key"}
            />
          </Form.Item>
          <Space size={SPACE.lg}>
            <Form.Item name="enabled" valuePropName="checked" noStyle>
              <Checkbox>启用</Checkbox>
            </Form.Item>
            <Form.Item name="is_default" valuePropName="checked" noStyle>
              <Checkbox>设为默认模型（AI 点评使用）</Checkbox>
            </Form.Item>
          </Space>
        </Form>
      </Modal>
    </Space>
  );
}
