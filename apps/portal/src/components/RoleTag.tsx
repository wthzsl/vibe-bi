/**
 * 角色标签：admin/developer/viewer 的配色语义集中定义（原先内联在 App.tsx）。
 */
import { Tag } from "antd";

const ROLE_COLOR: Record<string, string> = {
  admin: "red",
  developer: "blue",
  viewer: "default",
};

export function RoleTag({ role }: { role: string }) {
  return <Tag color={ROLE_COLOR[role] ?? "default"}>{role}</Tag>;
}
