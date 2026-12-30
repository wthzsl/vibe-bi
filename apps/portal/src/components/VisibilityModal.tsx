/**
 * 可见范围弹窗：作者与管理员共用。
 * 默认仅开发者和管理员可见；可额外指定用户（按姓名/工号/部门搜索）或用户组；全员可见需显式选择。
 */
import { Alert, App, Button, Modal, Radio, Select, Space, Spin, Typography } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent } from "react";

import { api, type GroupOption, type UserOption, type VisibilityScope } from "../api";
import { SPACE } from "../theme/layout";

const LEGACY_SCOPES = new Set(["roles", "departments", "employee_ids", "names"]);
// targets 里的用户组写法：与后端 dashboard_service.GROUP_TARGET_PREFIX 保持一致
const GROUP_TARGET_PREFIX = "group:";

function optionLabel(user: UserOption): string {
  const base = `${user.name}（${user.employee_id}）`;
  return user.department ? `${base} · ${user.department}` : base;
}

function stop(event: MouseEvent) {
  event.stopPropagation();
}

export function VisibilityModal({
  reportKey,
  reportName,
  open,
  onClose,
  onSaved,
}: {
  reportKey: string;
  reportName: string;
  open: boolean;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}) {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [scope, setScope] = useState<VisibilityScope>("restricted");
  const [selected, setSelected] = useState<UserOption[]>([]);
  const [groups, setGroups] = useState<GroupOption[]>([]);
  const [selectedGroups, setSelectedGroups] = useState<GroupOption[]>([]);
  const [keyword, setKeyword] = useState("");
  const [results, setResults] = useState<UserOption[]>([]);
  const [searching, setSearching] = useState(false);
  const [legacyWarning, setLegacyWarning] = useState(false);
  const searchSeq = useRef(0);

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
    let cancelled = false;
    setLoading(true);
    setKeyword("");
    setResults([]);
    setLegacyWarning(false);
    setSelected([]);
    setGroups([]);
    setSelectedGroups([]);
    setScope("restricted");
    void Promise.all([
      api.getVisibility(reportKey),
      api.listGroups().catch(() => [] as GroupOption[]),
    ])
      .then(([info, groupList]) => {
        if (cancelled) return;
        setGroups(groupList);
        if (LEGACY_SCOPES.has(info.scope)) {
          setLegacyWarning(true);
          setScope("restricted");
          setSelected([]);
          return;
        }
        if (info.scope === "users") {
          const users = [...info.users];
          const known = new Set(users.map((user) => String(user.id)));
          const pickedGroups = new Map<number, GroupOption>();
          for (const target of info.targets) {
            if (target.startsWith(GROUP_TARGET_PREFIX)) {
              const groupId = Number(target.slice(GROUP_TARGET_PREFIX.length));
              if (!Number.isInteger(groupId)) continue;
              const knownGroup = groupList.find((group) => group.id === groupId);
              pickedGroups.set(
                groupId,
                knownGroup ?? { id: groupId, name: `用户组 #${groupId}`, member_count: 0 },
              );
              continue;
            }
            if (!known.has(target)) {
              users.push({
                id: Number(target),
                name: `用户 #${target}`,
                employee_id: target,
                department: null,
              });
            }
          }
          setScope("users");
          setSelected(users);
          setSelectedGroups([...pickedGroups.values()]);
        } else {
          setScope(info.scope === "all" ? "all" : "restricted");
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        message.error(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, reportKey, message]);

  useEffect(() => {
    if (!open || scope !== "users") return;
    void search(keyword);
  }, [open, scope, keyword, search]);

  const options = useMemo(() => {
    const merged = new Map<number, UserOption>();
    for (const user of results) merged.set(user.id, user);
    for (const user of selected) if (!merged.has(user.id)) merged.set(user.id, user);
    return [...merged.values()].map((user) => ({
      value: String(user.id),
      label: optionLabel(user),
    }));
  }, [results, selected]);

  const groupOptions = useMemo(() => {
    const merged = new Map<number, GroupOption>();
    for (const group of groups) merged.set(group.id, group);
    for (const group of selectedGroups) if (!merged.has(group.id)) merged.set(group.id, group);
    return [...merged.values()].map((group) => ({
      value: group.id,
      label: `${group.name}（${group.member_count} 人）`,
    }));
  }, [groups, selectedGroups]);

  const save = async () => {
    if (scope === "users" && selected.length === 0 && selectedGroups.length === 0) {
      message.error("指定用户或用户组时至少需要选择一个");
      return;
    }
    setSaving(true);
    try {
      const targets =
        scope === "users"
          ? [
              ...selected.map((user) => String(user.id)),
              ...selectedGroups.map((group) => `${GROUP_TARGET_PREFIX}${group.id}`),
            ]
          : [];
      await api.updateVisibility(reportKey, scope, targets);
      message.success(`「${reportName}」可见范围已更新`);
      await onSaved();
      onClose();
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      title={`可见范围 · ${reportName}`}
      width={560}
      onCancel={(event) => {
        event?.stopPropagation();
        onClose();
      }}
      footer={
        <Space onClick={stop}>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={saving} disabled={loading} onClick={() => void save()}>
            保存
          </Button>
        </Space>
      }
    >
      <div onClick={stop}>
        {loading ? (
          <Spin style={{ display: "block", margin: `${SPACE.lg}px 0` }} />
        ) : (
          <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
            {legacyWarning ? (
              <Alert
                type="warning"
                showIcon
                message="该报表使用了旧版可见范围配置（角色/部门/账号/姓名），请重新选择后保存。"
              />
            ) : null}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              作者、管理员和其他开发者始终可见；分享链接不受可见范围影响。选择用户组即整组成员可见，用户组在「平台管理
              → 用户组管理」维护。
            </Typography.Text>
            <Radio.Group
              value={scope}
              onChange={(event) => setScope(event.target.value as VisibilityScope)}
              style={{ width: "100%" }}
            >
              <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
                <div>
                  <Radio value="restricted">仅开发者和管理员（默认）</Radio>
                  <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: 0 }}>
                    只有作者、管理员和其他开发者能看到，业务用户看不到。
                  </Typography.Paragraph>
                </div>
                <div>
                  <Radio value="users">指定用户或用户组</Radio>
                  <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: 0 }}>
                    在开发者和管理员之外，再允许选中的业务用户或用户组查看。
                  </Typography.Paragraph>
                </div>
                <div>
                  <Radio value="all">全员可见</Radio>
                  <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: 0 }}>
                    所有已登录的平台用户都能看到。
                  </Typography.Paragraph>
                </div>
              </Space>
            </Radio.Group>
            {scope === "users" ? (
              <Space direction="vertical" size={SPACE.sm} style={{ width: "100%" }}>
                <Select
                  mode="multiple"
                  showSearch
                  filterOption={false}
                  aria-label="指定用户"
                  placeholder="搜索姓名、工号或部门"
                  style={{ width: "100%" }}
                  value={selected.map((user) => String(user.id))}
                  options={options}
                  loading={searching}
                  searchValue={keyword}
                  onSearch={setKeyword}
                  onChange={(values: string[]) => {
                    const byId = new Map<number, UserOption>();
                    for (const user of [...selected, ...results]) byId.set(user.id, user);
                    setSelected(
                      values
                        .map((value) => byId.get(Number(value)))
                        .filter((user): user is UserOption => user !== undefined),
                    );
                  }}
                  notFoundContent={searching ? <Spin size="small" /> : "没有匹配的用户"}
                />
                <Select
                  mode="multiple"
                  showSearch
                  optionFilterProp="label"
                  aria-label="用户组"
                  placeholder="或选择用户组（整组成员可见）"
                  style={{ width: "100%" }}
                  value={selectedGroups.map((group) => group.id)}
                  options={groupOptions}
                  onChange={(values: number[]) => {
                    const byId = new Map<number, GroupOption>();
                    for (const group of [...selectedGroups, ...groups]) byId.set(group.id, group);
                    setSelectedGroups(
                      values
                        .map((value) => byId.get(value))
                        .filter((group): group is GroupOption => group !== undefined),
                    );
                  }}
                  notFoundContent="还没有用户组，可在「平台管理 → 用户组管理」创建"
                />
              </Space>
            ) : null}
          </Space>
        )}
      </div>
    </Modal>
  );
}
