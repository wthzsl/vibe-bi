/**
 * 语义状态标签：把散落的「success/警告/中性」配色语义收敛到一处。
 * 只用语义名 → antd 颜色名映射，不出现十六进制字面量（受 eslint 十六进制禁令约束）。
 */
import { Tag } from "antd";
import type { ReactNode } from "react";

export type Tone = "success" | "warning" | "info" | "danger" | "neutral";

const TONE_COLOR: Record<Tone, string> = {
  success: "green",
  warning: "orange",
  info: "blue",
  danger: "red",
  neutral: "default",
};

export function StatusTag({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <Tag color={TONE_COLOR[tone]}>{children}</Tag>;
}
