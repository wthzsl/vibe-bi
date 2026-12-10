/**
 * 角色标签：admin/developer/viewer 的配色与中文名集中定义。
 * 界面上面向所有人展示中文，别把内部角色码直接露给业务用户。
 */
import { Tag } from "antd";

const ROLE_META: Record<string, { color: string; label: string }> = {
  admin: { color: "red", label: "管理员" },
  developer: { color: "blue", label: "开发者" },
  viewer: { color: "default", label: "查看者" },
};

export function RoleTag({ role }: { role: string }) {
  const meta = ROLE_META[role] ?? { color: "default", label: role };
  return <Tag color={meta.color}>{meta.label}</Tag>;
}
