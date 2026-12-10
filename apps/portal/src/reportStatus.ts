/** 报表状态文案：全站只有两种 已上线 / 已下线（保存后未上线、主动下线都算下线）。 */
import type { Tone } from "./components/StatusTag";

export interface ReportStatusSource {
  status: string;
  current_version: number | null;
}

export function reportStatusMeta(item: ReportStatusSource): { text: string; tone: Tone } {
  if (item.status === "active" && item.current_version != null) {
    return { text: "已上线", tone: "success" };
  }
  return { text: "已下线", tone: "neutral" };
}

export function formatUpdatedAt(value: string | null): string {
  if (!value) return "—";
  return value.replace("T", " ").replace("Z", "").slice(0, 16);
}
