/**
 * 报表操作菜单（只给作者本人与 admin 渲染）：上线 / 下线 / 历史版本回滚 / 删除 / 生成分享链接。
 * 状态语义与后端一致：active=已上线、offline=已下线（业务用户隐身但保留线上版本）、
 * archived=已删除（软删除）。回滚统一走 /rollback：把选中版本的配置复制成新版本号再上线，
 * 历史链只追加，不会因为把指针挪回旧版本而被留存策略削掉更新的快照。
 * 分享链接是免登录只读的 /s/<token>，给帆软报表目录挂外部链接用。
 */
import {
  Alert,
  App,
  Button,
  Checkbox,
  Dropdown,
  Input,
  Modal,
  Select,
  Space,
  Spin,
  Table,
  Typography,
} from "antd";
import type { MenuProps } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useState } from "react";
import type { MouseEvent } from "react";

import { api, type DashboardSummary, type ShareCreated, type VersionItem } from "../api";
import { useAuth } from "../auth";
import { copyText } from "../clipboard";
import { SPACE } from "../theme/layout";
import { StatusTag } from "./StatusTag";

/** 版本时间只显示到分钟，够用且不挤表格宽度 */
function versionTime(value: string | null): string {
  return value ? value.slice(0, 16).replace("T", " ") : "-";
}

/** 阻止冒泡到卡片 onClick，避免点操作按钮时跳进报表页 */
function stop(event: MouseEvent) {
  event.stopPropagation();
}

/** 弹层内的按钮：先拦冒泡再执行（否则卡片 onClick 会把弹窗一起卸载） */
function act(run: () => void) {
  return (event: MouseEvent) => {
    event.stopPropagation();
    run();
  };
}

export function ReportActions({
  item,
  onChanged,
}: {
  item: DashboardSummary;
  onChanged: () => Promise<void>;
}) {
  const { message, modal } = App.useApp();
  const { profile } = useAuth();
  // 分享链接按生成人的行级权限取数：全量账号发出的链接等于放出全公司数据，必须显式确认
  const myScope = (profile?.attributes?.org_code ?? "").toUpperCase();
  const isAllScope = myScope === "ALL";
  const [scopeAck, setScopeAck] = useState(false);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versions, setVersions] = useState<VersionItem[] | null>(null);
  // 分享链接：每份报表只有一条，打开弹窗先查当前链接，有就显示，没有才给生成表单
  const [shareOpen, setShareOpen] = useState(false);
  const [share, setShare] = useState<ShareCreated | null>(null);
  const [shareLoading, setShareLoading] = useState(false);
  const [shareHours, setShareHours] = useState(24 * 30);
  const [sharing, setSharing] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const shareUrl = share ? `${window.location.origin}/s/${share.token}` : "";

  /** 上线/下线/删除/回滚共用一套提示与刷新流程 */
  const run = useCallback(
    async (action: () => Promise<unknown>, success: string) => {
      try {
        await action();
        message.success(success);
        await onChanged();
      } catch (err: unknown) {
        message.error(err instanceof Error ? err.message : String(err));
      }
    },
    [message, onChanged],
  );

  const openVersions = async () => {
    setVersionsOpen(true);
    setVersions(null);
    try {
      setVersions(await api.listVersions(item.report_key));
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  // 已上线 → 提供下线；其余提供「发布上线」：已下线的按原来那个线上版本恢复（只改状态），
  // 从未上线的走发布，把最新快照推到线上
  const published = item.status === "active" && item.current_version != null;
  const goOnline = () =>
    item.current_version != null
      ? void run(
          () => api.updateStatus(item.report_key, "active"),
          `「${item.name}」已发布上线，线上版本 v${item.current_version}`,
        )
      : void run(() => api.publish(item.report_key), `「${item.name}」已发布上线`);

  const archive = () =>
    modal.confirm({
      title: `删除「${item.name}」？`,
      content: "报表从所有人的目录里消失，数据与保留的版本仍可找回。",
      okText: "确认删除",
      cancelText: "取消",
      okButtonProps: { danger: true },
      onOk: () =>
        run(() => api.updateStatus(item.report_key, "archived"), `已删除「${item.name}」`),
    });

  const menuItems: MenuProps["items"] = [
    published ? { key: "offline", label: "下线" } : { key: "online", label: "发布上线" },
    {
      key: "share",
      label: "生成分享链接",
      // 没有发布版页面就没有可分享的内容
      disabled: !published,
    },
    { key: "versions", label: "历史版本" },
    { key: "archive", label: "删除", danger: true, disabled: item.status === "archived" },
  ];

  // 菜单通过 portal 挂在 body，但 React 事件仍会冒泡到卡片的 onClick（跳报表页并拆掉本页组件），
  // 所以这里必须先拦下
  const onMenuClick: MenuProps["onClick"] = ({ key, domEvent }) => {
    domEvent.stopPropagation();
    if (key === "versions") void openVersions();
    else if (key === "share") void openShare();
    else if (key === "archive") archive();
    else if (key === "offline")
      void run(
        () => api.updateStatus(item.report_key, "offline"),
        `「${item.name}」已下线，业务用户不再可见`,
      );
    else goOnline();
  };

  const openShare = async () => {
    setShareOpen(true);
    setShare(null);
    setScopeAck(false);
    setShareHours(24 * 30);
    setShareLoading(true);
    try {
      setShare(await api.currentShare(item.report_key));
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setShareLoading(false);
    }
  };

  const saveShare = async () => {
    const updating = share !== null;
    setSharing(true);
    try {
      setShare(await api.saveShare(item.report_key, shareHours));
      if (updating) message.success("有效期已更新");
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSharing(false);
    }
  };

  const copyShare = async () => {
    if (await copyText(shareUrl)) message.success("链接已复制");
    else message.warning("浏览器拒绝了复制，请手动选中地址复制");
  };

  const revokeShare = () =>
    modal.confirm({
      title: "撤销分享链接？",
      content: "撤销后任何人再打开这个地址都会失效，需要时可重新生成。",
      okText: "确认撤销",
      cancelText: "取消",
      okButtonProps: { danger: true },
      onOk: async () => {
        setRevoking(true);
        try {
          await api.revokeShare(item.report_key);
          setShare(null);
          message.success("链接已撤销");
        } catch (err: unknown) {
          message.error(err instanceof Error ? err.message : String(err));
        } finally {
          setRevoking(false);
        }
      },
    });

  const rollback = (row: VersionItem) =>
    run(() => api.rollback(item.report_key, row.id), `已回滚到 v${row.version}，已发布上线`);

  // 回滚与删除统一用 modal.confirm，两处确认弹层的样式与交互保持一致
  const confirmRollback = (row: VersionItem) => {
    modal.confirm({
      title: `回到 v${row.version}？`,
      content: "会把该版本的配置复制成新版本号并立即上线，平台仍按留存策略只保留最近几个版本。",
      okText: "确认回滚",
      cancelText: "取消",
      onOk: () => rollback(row),
    });
  };

  const columns: ColumnsType<VersionItem> = [
    {
      title: "版本",
      dataIndex: "version",
      width: 130,
      render: (value: number, row) => (
        <Space size={SPACE.xs}>
          <Typography.Text>v{value}</Typography.Text>
          {row.is_current && <StatusTag tone="success">当前线上</StatusTag>}
        </Space>
      ),
    },
    { title: "说明", dataIndex: "note", render: (value: string | null) => value ?? "-" },
    { title: "时间", dataIndex: "created_at", width: 150, render: versionTime },
    {
      title: "操作",
      key: "actions",
      width: 140,
      render: (_: unknown, row) =>
        row.is_current ? (
          <Typography.Text type="secondary">—</Typography.Text>
        ) : (
          <Button size="small" type="link" onClick={act(() => confirmRollback(row))}>
            回滚到此版本
          </Button>
        ),
    },
  ];

  return (
    <>
      <Dropdown menu={{ items: menuItems, onClick: onMenuClick }} trigger={["click"]}>
        {/* 点点点图标用文本占位：@ant-design/icons 不是本包直接依赖，不为一个图标加依赖；
            不用 Tooltip 包裹，Dropdown 会把触发器 props 传给 Tooltip 而不是 Button，弹层会打不开 */}
        <Button
          size="small"
          type="text"
          title="报表操作"
          aria-label={`${item.name} 操作`}
          onClick={stop}
          style={{ fontWeight: 700, lineHeight: 1 }}
        >
          ⋯
        </Button>
      </Dropdown>
      <Modal
        open={versionsOpen}
        title={`历史版本 · ${item.name}`}
        footer={null}
        width={640}
        onCancel={() => setVersionsOpen(false)}
      >
        <div onClick={stop}>
          <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
            平台按留存策略只保留最近的若干版本（含线上版本）；回滚会把选中版本的配置复制成新版本号并立即上线。
          </Typography.Paragraph>
          <Table<VersionItem>
            rowKey="id"
            size="small"
            loading={versions === null}
            dataSource={versions ?? []}
            pagination={false}
            columns={columns}
          />
        </div>
      </Modal>
      <Modal
        open={shareOpen}
        title={`分享链接 · ${item.name}`}
        onCancel={() => setShareOpen(false)}
        footer={
          shareLoading ? null : share ? (
            <Space>
              <Button danger loading={revoking} onClick={act(() => void revokeShare())}>
                撤销链接
              </Button>
              <Button onClick={act(() => void copyShare())}>复制链接</Button>
              <Button type="primary" loading={sharing} onClick={act(() => void saveShare())}>
                更新有效期
              </Button>
            </Space>
          ) : (
            <Space>
              <Button onClick={act(() => setShareOpen(false))}>取消</Button>
              <Button
                type="primary"
                loading={sharing}
                disabled={myScope === "" || (isAllScope && !scopeAck)}
                onClick={act(() => void saveShare())}
              >
                生成链接
              </Button>
            </Space>
          )
        }
      >
        {shareLoading ? (
          <Spin style={{ display: "block", margin: `${SPACE.lg}px 0` }} />
        ) : share ? (
          <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
            <Input
              readOnly
              value={shareUrl}
              onFocus={(event) => event.currentTarget.select()}
              aria-label="分享链接地址"
            />
            <Space>
              <Typography.Text>有效期</Typography.Text>
              <Select
                value={shareHours}
                onChange={setShareHours}
                style={{ width: 140 }}
                options={[
                  { value: 24 * 7, label: "7 天" },
                  { value: 24 * 30, label: "30 天" },
                ]}
              />
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                累计访问 {share.view_count} 次
              </Typography.Text>
            </Space>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {share.expires_at
                ? `当前 ${share.expires_at.slice(0, 16).replace("T", " ")} 到期；`
                : ""}
              调整有效期会从现在重新计时。任何人拿到地址都能看这份报表（取数按你的数据权限），
              页面不提供导出；报表下线或删除后链接自动失效。
            </Typography.Text>
          </Space>
        ) : (
          <Space direction="vertical" size={SPACE.md} style={{ width: "100%" }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              把地址贴到帆软报表目录的「更多操作 →
              外部链接」：点开就在浏览器里直接看，不用登录平台。同一份报表只会有一条链接，
              到期后自动消失；随时可以在这里调整有效期或撤销。
            </Typography.Text>
            {isAllScope ? (
              <Alert
                type="warning"
                showIcon
                message="你的数据范围是「全部组织」"
                description="这条链接会按你的全量权限取数，拿到链接的人能看到所有组织的数据。仅在确有需要时生成，并注意控制转发范围。"
                action={
                  <Checkbox
                    checked={scopeAck}
                    onChange={(event) => setScopeAck(event.target.checked)}
                  >
                    我已知晓
                  </Checkbox>
                }
              />
            ) : myScope === "" ? (
              <Alert
                type="error"
                showIcon
                message="你的账号未配置数据范围，生成的链接取数会失败，请联系管理员先补数据范围。"
              />
            ) : null}
            <Space>
              <Typography.Text>有效期</Typography.Text>
              <Select
                value={shareHours}
                onChange={setShareHours}
                style={{ width: 140 }}
                options={[
                  { value: 24 * 7, label: "7 天" },
                  { value: 24 * 30, label: "30 天" },
                ]}
              />
            </Space>
          </Space>
        )}
      </Modal>
    </>
  );
}
