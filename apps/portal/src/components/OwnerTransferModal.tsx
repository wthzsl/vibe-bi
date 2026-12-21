/**
 * 转让负责人弹窗：当前作者与管理员可见。
 * 只能转给开发者或管理员；转让后原负责人不再能修改该报表，操作写入审计日志。
 */
import { App, Button, Modal, Select, Space, Typography } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";

import { api, type UserOption } from "../api";

function optionLabel(user: UserOption): string {
  const base = `${user.name}（${user.employee_id}）`;
  return user.department ? `${base} · ${user.department}` : base;
}

export function OwnerTransferModal({
  reportKey,
  reportName,
  currentOwnerId,
  open,
  onClose,
  onTransferred,
}: {
  reportKey: string;
  reportName: string;
  currentOwnerId: number | null;
  open: boolean;
  onClose: () => void;
  onTransferred: () => Promise<void> | void;
}) {
  const { message, modal } = App.useApp();
  const [keyword, setKeyword] = useState("");
  const [results, setResults] = useState<UserOption[]>([]);
  const [searching, setSearching] = useState(false);
  const [selected, setSelected] = useState<UserOption | null>(null);
  const [saving, setSaving] = useState(false);
  const searchSeq = useRef(0);

  const search = useCallback(async (term: string) => {
    const seq = ++searchSeq.current;
    setSearching(true);
    try {
      const users = await api.searchUsers(term, true);
      if (seq === searchSeq.current) setResults(users);
    } catch {
      if (seq === searchSeq.current) setResults([]);
    } finally {
      if (seq === searchSeq.current) setSearching(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    return () => {
      setKeyword("");
      setSelected(null);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    void search(keyword);
  }, [open, keyword, search]);

  const confirm = () => {
    if (!selected) {
      message.error("请选择新的负责人");
      return;
    }
    modal.confirm({
      title: `把「${reportName}」转让给 ${selected.name}？`,
      content:
        "转让后只有新负责人和管理员能修改、上下线、回滚该报表，你将不能再修改；审计日志会记录本次转让。",
      okText: "确认转让",
      cancelText: "取消",
      onOk: async () => {
        setSaving(true);
        try {
          await api.transferOwner(reportKey, selected.id);
          message.success(`「${reportName}」已转让给 ${selected.name}`);
          await onTransferred();
          onClose();
        } catch (err: unknown) {
          message.error(err instanceof Error ? err.message : String(err));
        } finally {
          setSaving(false);
        }
      },
    });
  };

  return (
    <Modal
      open={open}
      title={`转让负责人 · ${reportName}`}
      width={520}
      onCancel={(event) => {
        event?.stopPropagation();
        onClose();
      }}
      footer={
        <Space onClick={(event) => event.stopPropagation()}>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={saving} disabled={!selected} onClick={confirm}>
            确认转让
          </Button>
        </Space>
      }
    >
      <Space
        direction="vertical"
        size={12}
        style={{ width: "100%" }}
        onClick={(event) => event.stopPropagation()}
      >
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          只能转让给开发者或管理员。转让后原负责人不能再修改该报表，管理员始终保留管理权限。
        </Typography.Text>
        <Select
          showSearch
          filterOption={false}
          aria-label="新负责人"
          placeholder="搜索姓名、工号或部门"
          style={{ width: "100%" }}
          value={selected ? String(selected.id) : undefined}
          options={[...results, ...(selected ? [selected] : [])]
            .filter((user) => user.id !== currentOwnerId)
            .map((user) => ({ value: String(user.id), label: optionLabel(user) }))}
          loading={searching}
          searchValue={keyword}
          onSearch={setKeyword}
          onChange={(value: string) => {
            setSelected(results.find((user) => String(user.id) === value) ?? null);
          }}
          notFoundContent={searching ? "搜索中…" : "没有匹配的开发者"}
        />
      </Space>
    </Modal>
  );
}
