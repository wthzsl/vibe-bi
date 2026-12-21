/**
 * 报表操作菜单（只给作者本人与 admin 渲染）：上线 / 下线 / 历史版本回滚 / 删除 / 可见范围 / 生成分享链接。
 * 状态语义与后端一致：active=已上线、offline=已下线（业务用户隐身但保留线上版本）、
 * archived=已删除（软删除）。回滚统一走 /rollback：把选中版本的配置复制成新版本号并立即生效，
 * 已上线报表会被旧版本覆盖，因此确认弹窗要明确提示覆盖；历史链只追加，不会因为替换而削掉更新的快照。
 * 分享链接是免登录只读的 /s/<token>，给帆软报表目录挂外部链接用。
 */
import { App, Button, Dropdown, Input, Modal, Select, Space, Spin, Table, Typography } from "antd";
import type { MenuProps } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useCallback, useState } from "react";
import type { MouseEvent } from "react";

import { api, type DashboardSummary, type ShareCreated, type VersionItem } from "../api";
import { copyText } from "../clipboard";
import { SPACE } from "../theme/layout";
import { OwnerTransferModal } from "./OwnerTransferModal";
import { StatusTag } from "./StatusTag";
import { TimeText } from "./TimeText";
import { VisibilityModal } from "./VisibilityModal";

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
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versions, setVersions] = useState<VersionItem[] | null>(null);
  const [visibilityOpen, setVisibilityOpen] = useState(false);
  const [transferOpen, setTransferOpen] = useState(false);
  // 分享链接：每份报表只有一条，打开弹窗先查当前链接，有就显示，没有才给生成表单
  const [shareOpen, setShareOpen] = useState(false);
  const [share, setShare] = useState<ShareCreated | null>(null);
  const [shareLoading, setShareLoading] = useState(false);
  const [shareHours, setShareHours] = useState(24 * 30);
  const [sharing, setSharing] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const shareUrl = share ? (share.url ?? `${window.location.origin}/s/${share.token}`) : "";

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

  // 已上线 → 提供下线；已下线 → 提供上线（线上版本就是最近保存的那份）。
  // 还没保存过版本就没有可展示的内容，上线入口置灰。
  const online = item.status === "active" && item.current_version != null;
  const hasVersion = item.current_version != null;
  const goOnline = () =>
    void run(
      () => api.updateStatus(item.report_key, "active"),
      `「${item.name}」已上线，业务同事现在可以看到`,
    );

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
    online
      ? { key: "offline", label: "下线" }
      : { key: "online", label: "上线", disabled: !hasVersion },
    { key: "visibility", label: "可见范围" },
    {
      key: "share",
      label: "生成分享链接",
      // 没有上线页面就没有可分享的内容
      disabled: !online,
    },
    { key: "versions", label: "历史版本" },
    { key: "transfer", label: "转让负责人" },
    { key: "archive", label: "删除", danger: true, disabled: item.status === "archived" },
  ];

  // 菜单通过 portal 挂在 body，但 React 事件仍会冒泡到卡片的 onClick（跳报表页并拆掉本页组件），
  // 所以这里必须先拦下
  const onMenuClick: MenuProps["onClick"] = ({ key, domEvent }) => {
    domEvent.stopPropagation();
    if (key === "versions") void openVersions();
    else if (key === "visibility") setVisibilityOpen(true);
    else if (key === "transfer") setTransferOpen(true);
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
    run(
      () => api.rollback(item.report_key, row.id),
      online
        ? `已回滚到 v${row.version}，线上版本已替换`
        : `已回滚到 v${row.version}，报表仍为下线，上线后生效`,
    );

  // 回滚与删除统一用 modal.confirm，两处确认弹层的样式与交互保持一致
  const confirmRollback = (row: VersionItem) => {
    modal.confirm({
      title: `回到 v${row.version}？`,
      content: online
        ? "会用该版本立即覆盖当前线上内容，业务用户马上看到旧版本；配置会复制成新版本号，原版本仍可在历史里找回。"
        : "会把该版本的配置复制成新版本号；报表仍是下线状态，点上线后才对外可见。",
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
    {
      title: "时间",
      dataIndex: "created_at",
      width: 150,
      render: (value: string | null) => <TimeText value={value} />,
    },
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
            平台按留存策略只保留最近的若干版本（含当前版本）；回滚会把选中版本的配置复制成新版本号并立即生效，已上线报表会被覆盖。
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
      <VisibilityModal
        reportKey={item.report_key}
        reportName={item.name}
        open={visibilityOpen}
        onClose={() => setVisibilityOpen(false)}
        onSaved={onChanged}
      />
      <OwnerTransferModal
        reportKey={item.report_key}
        reportName={item.name}
        currentOwnerId={item.owner_id}
        open={transferOpen}
        onClose={() => setTransferOpen(false)}
        onTransferred={onChanged}
      />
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
              <Button type="primary" loading={sharing} onClick={act(() => void saveShare())}>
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
              调整有效期会从现在重新计时。任何人拿到地址都能看这份报表（取数按生成人的权限），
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
