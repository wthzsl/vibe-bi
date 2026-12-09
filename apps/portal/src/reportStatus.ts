/** 报表状态文案：全站统一 已上线 / 草稿 / 已下线 / 已删除。 */
import type { Tone } from "./components/StatusTag";

export interface ReportStatusSource {
  status: string;
  current_version: number | null;
}

export function reportStatusMeta(item: ReportStatusSource): { text: string; tone: Tone } {
  if (item.status === "archived") return { text: "已删除", tone: "danger" };
  if (item.status === "offline") return { text: "已下线", tone: "neutral" };
  if (item.current_version == null) return { text: "草稿", tone: "warning" };
  return { text: "已上线", tone: "success" };
}

export function formatUpdatedAt(value: string | null): string {
  if (!value) return "—";
  return value.replace("T", " ").replace("Z", "").slice(0, 16);
}
