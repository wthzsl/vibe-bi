/**
 * 性能管理（仅 admin）：全局默认查询超时 + 按报表单独设置查询超时。
 * 报表单独设置优先，留空表示跟随全局默认。
 */
import { App, Button, Form, Input, InputNumber, Modal, Space, Table, Typography } from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type PerformanceOverview, type PerformanceReportItem } from "../api";
import { StatusTag } from "../components/StatusTag";
import { SPACE } from "../theme/layout";

const PAGE_SIZE = 10;

export function PerformancePanel() {
  const { message } = App.useApp();
  const [overview, setOverview] = useState<PerformanceOverview | null>(null);
  const [loading, setLoading] = useState(false);
  const [defaultValue, setDefaultValue] = useState<number | null>(null);
  const [savingDefault, setSavingDefault] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<PerformanceReportItem | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [savingReport, setSavingReport] = useState(false);
  const [form] = Form.useForm<{ query_timeout_seconds: number | null }>();

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.adminPerformance();
      setOverview(data);
      setDefaultValue(data.default_query_timeout_seconds);
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const filtered = useMemo(() => {
    const items = overview?.reports ?? [];
    const q = keyword.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) => item.name.toLowerCase().includes(q) || item.report_key.toLowerCase().includes(q),
    );
  }, [overview, keyword]);

  const defaultSeconds = overview?.default_query_timeout_seconds ?? null;
  const minSeconds = overview?.min_query_timeout_seconds ?? 1;
  const maxSeconds = overview?.max_query_timeout_seconds ?? 3600;

  const saveDefault = async () => {
    if (defaultValue === null || defaultValue === undefined) {
      message.error("请输入默认查询超时时间");
      return;
    }
    setSavingDefault(true);
    try {
      const result = await api.adminUpdateDefaultTimeout(defaultValue);
      message.success(`已保存默认查询超时：${result.default_query_timeout_seconds} 秒`);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingDefault(false);
    }
  };

  const openEdit = (row: PerformanceReportItem) => {
    setEditing(row);
    form.resetFields();
    form.setFieldsValue({ query_timeout_seconds: row.query_timeout_seconds });
    setModalOpen(true);
  };

  const saveReport = async () => {
    if (!editing) return;
    let values: { query_timeout_seconds: number | null };
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    setSavingReport(true);
    try {
      const seconds = values.query_timeout_seconds ?? null;
      await api.adminUpdateReportTimeout(editing.report_key, seconds);
      message.success(
        seconds === null
          ? `${editing.name}：已恢复跟随默认超时`
          : `${editing.name}：超时已设为 ${seconds} 秒`,
      );
      setModalOpen(false);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingReport(false);
    }
  };

  return (
    <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
      <Space wrap size={SPACE.sm} align="center">
        <Typography.Text strong>默认查询超时</Typography.Text>
        <InputNumber
          aria-label="默认查询超时"
          min={minSeconds}
          max={maxSeconds}
          precision={0}
          value={defaultValue}
          onChange={(value) => setDefaultValue(value)}
          disabled={savingDefault}
          style={{ width: 140 }}
        />
        <Typography.Text type="secondary">秒</Typography.Text>
        <Button
          type="primary"
          loading={savingDefault}
          disabled={!overview || defaultValue === defaultSeconds}
          onClick={() => void saveDefault()}
        >
          保存默认值
        </Button>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          未单独设置超时的报表都使用该值（{minSeconds}-{maxSeconds} 秒）；修改后立即生效。
        </Typography.Text>
      </Space>

      <Space wrap size={SPACE.sm}>
        <Input.Search
          size="small"
          allowClear
          value={keyword}
          placeholder="搜索报表名称/标识"
          aria-label="搜索报表"
          style={{ width: 240 }}
          onChange={(event) => {
            setKeyword(event.target.value);
            setPage(1);
          }}
        />
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          可为耗时较长的报表单独调大查询超时，留空则跟随默认值。
        </Typography.Text>
      </Space>

      <Table<PerformanceReportItem>
        rowKey="report_key"
        size="small"
        loading={loading}
        dataSource={filtered}
        pagination={{
          current: page,
          pageSize: PAGE_SIZE,
          showSizeChanger: false,
          onChange: setPage,
          hideOnSinglePage: filtered.length <= PAGE_SIZE,
        }}
        locale={{ emptyText: "暂无报表" }}
        columns={[
          { title: "报表", dataIndex: "name" },
          { title: "标识", dataIndex: "report_key" },
          {
            title: "状态",
            key: "status",
            width: 88,
            render: (_, row) =>
              row.status === "active" ? (
                <StatusTag tone="success">已上线</StatusTag>
              ) : (
                <StatusTag tone="neutral">已下线</StatusTag>
              ),
          },
          {
            title: "查询超时",
            key: "timeout",
            width: 180,
            render: (_, row) =>
              row.query_timeout_seconds === null ? (
                <Typography.Text type="secondary">
                  跟随默认（{defaultSeconds ?? "-"} 秒）
                </Typography.Text>
              ) : (
                <span>{row.query_timeout_seconds} 秒</span>
              ),
          },
          {
            title: "操作",
            key: "action",
            width: 100,
            render: (_, row) => (
              <Button size="small" onClick={() => openEdit(row)}>
                设置
              </Button>
            ),
          },
        ]}
      />

      <Modal
        open={modalOpen}
        title={editing ? `查询超时：${editing.name}` : "查询超时"}
        width={480}
        onCancel={() => setModalOpen(false)}
        footer={[
          <Button key="cancel" disabled={savingReport} onClick={() => setModalOpen(false)}>
            取消
          </Button>,
          <Button key="ok" type="primary" loading={savingReport} onClick={() => void saveReport()}>
            保存
          </Button>,
        ]}
      >
        <Form form={form} layout="vertical" autoComplete="off">
          <Form.Item
            name="query_timeout_seconds"
            label="查询超时（秒）"
            extra={`留空表示跟随全局默认（当前 ${
              defaultSeconds ?? "-"
            } 秒）；范围 ${minSeconds}-${maxSeconds} 秒`}
          >
            <InputNumber
              aria-label="报表查询超时"
              min={minSeconds}
              max={maxSeconds}
              precision={0}
              placeholder="留空跟随默认"
              style={{ width: "100%" }}
            />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}
