/**
 * 页面骨架：统一「留白 + 可选的等宽居中 + 右侧操作区」。
 * 页面标题与引导文案由各页面自己放在内容顶部（目录页即如此）。
 * 需要操作按钮的页面用 `actions` 放到内容右上角。
 * 表格/审计类页面传 `fluid` 占满视口宽度（不设上限），大屏上不被居中留白夹住。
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
  /** 流式全宽：去掉 max-width，只保留页面留白 */
  fluid?: boolean;
}

export function PageShell({
  actions,
  children,
  maxWidth = LAYOUT.contentMaxWidth,
  fullBleed = false,
  fluid = false,
}: PageShellProps) {
  const outer: CSSProperties = fullBleed
    ? { padding: SPACE.lg }
    : fluid
      ? { width: "100%", padding: LAYOUT.pagePadding }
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
