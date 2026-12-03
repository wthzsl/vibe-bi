/**
 * 页面骨架：统一「等宽居中 + 留白 + 右侧操作区」。
 * 顶部导航已经写明当前模块，页面内不再重复标题/副标题，把屏幕让给内容。
 * 需要操作按钮的页面用 `actions` 放到内容右上角。
 */
import { Space } from "antd";
import type { CSSProperties, ReactNode } from "react";

import { LAYOUT, SPACE } from "../theme/layout";

interface PageShellProps {
  actions?: ReactNode;
  children: ReactNode;
  /** 等宽内容最大宽度 */
  maxWidth?: number;
  /** 满幅布局（如报表 iframe 页），取消居中等宽容器 */
  fullBleed?: boolean;
}

export function PageShell({
  actions,
  children,
  maxWidth = LAYOUT.contentMaxWidth,
  fullBleed = false,
}: PageShellProps) {
  const outer: CSSProperties = fullBleed
    ? { padding: SPACE.lg }
    : { maxWidth, margin: "0 auto", padding: LAYOUT.pagePadding };

  return (
    <div style={outer}>
      {actions ? (
        <div
          style={{
            display: "flex",
            justifyContent: "flex-end",
            alignItems: "center",
            gap: SPACE.lg,
            marginBottom: SPACE.md,
          }}
        >
          <Space wrap>{actions}</Space>
        </div>
      ) : null}
      {children}
    </div>
  );
}
