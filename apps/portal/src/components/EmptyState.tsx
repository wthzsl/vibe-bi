/**
 * 统一空态/错误态：细线图标 + 一句标题 + 可选说明与操作。
 * 表格/选择器的内联空态也复用同一个图标，避免 antd 默认插画和整体极简风格冲突。
 */
import { Space, Typography } from "antd";
import type { CSSProperties, ReactNode } from "react";

import { SPACE } from "../theme/layout";

function DocIcon({ size = 36 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.3}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
      <path d="M14 3v5h5" />
    </svg>
  );
}

/** 表格、下拉等容器内的紧凑空态 */
export function EmptyHint({ children }: { children?: ReactNode }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: SPACE.sm,
        padding: `${SPACE.xl}px 0`,
        color: "var(--vb-text-muted)",
      }}
    >
      <DocIcon size={30} />
      <div style={{ fontSize: 13, color: "var(--vb-text-secondary)" }}>{children ?? "暂无数据"}</div>
    </div>
  );
}

interface EmptyStateProps {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  icon?: ReactNode;
  minHeight?: CSSProperties["minHeight"];
}

/** 整页空态：404、分享链接失效、报表加载失败 */
export function EmptyState({
  title,
  description,
  actions,
  icon,
  minHeight = "60vh",
}: EmptyStateProps) {
  return (
    <div
      style={{
        minHeight,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        textAlign: "center",
        padding: SPACE.xxl,
      }}
    >
      <div style={{ color: "var(--vb-text-muted)", marginBottom: SPACE.md }}>
        {icon ?? <DocIcon size={38} />}
      </div>
      <Typography.Text strong style={{ fontSize: 15 }}>
        {title}
      </Typography.Text>
      {description ? (
        <Typography.Text
          type="secondary"
          style={{ fontSize: 12, maxWidth: 460, marginTop: SPACE.sm }}
        >
          {description}
        </Typography.Text>
      ) : null}
      {actions ? (
        <Space style={{ marginTop: SPACE.lg }} wrap>
          {actions}
        </Space>
      ) : null}
    </div>
  );
}
