/**
 * 统一异步状态：error > loading > empty > 内容。
 * 替代散落在各页的 `<Alert>` / `<Skeleton>` / `<Spin margin>` / `<Empty>` 手写组合。
 */
import { Alert, Skeleton, Spin } from "antd";
import type { ReactNode } from "react";

import { SPACE } from "../theme/layout";
import { EmptyHint } from "./EmptyState";

interface PageStateProps {
  error?: string | null;
  loading?: boolean;
  empty?: boolean;
  emptyText?: ReactNode;
  /** 加载中形态：true 骨架屏，false 居中转圈 */
  skeleton?: boolean;
  children?: ReactNode;
}

export function PageState({
  error,
  loading,
  empty,
  emptyText = "暂无数据",
  skeleton = true,
  children,
}: PageStateProps) {
  if (error) {
    return <Alert type="error" showIcon message={error} />;
  }
  if (loading) {
    return skeleton ? (
      <Skeleton active />
    ) : (
      <Spin style={{ display: "block", margin: `${SPACE.xxl * 2}px auto` }} />
    );
  }
  if (empty) {
    return <EmptyHint>{emptyText}</EmptyHint>;
  }
  return <>{children}</>;
}
