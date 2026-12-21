/** 报表可见范围文案：目录卡片与管理页共用。 */
import type { Tone } from "./components/StatusTag";

export interface VisibilitySource {
  visibility_scope: string;
  visibility_count?: number;
}

export function visibilityMeta(item: VisibilitySource): { text: string; tone: Tone } {
  if (item.visibility_scope === "all") return { text: "全员可见", tone: "success" };
  const count = item.visibility_count ?? 0;
  if (count > 0) return { text: `指定 ${count} 人`, tone: "info" };
  return { text: "仅开发者和管理员", tone: "neutral" };
}
