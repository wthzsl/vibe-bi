/**
 * 时间文本：默认相对时间，悬停显示完整本地时间；空值可给自定义占位。
 */
import { formatDate, formatDateTime, formatRelative } from "../time";

interface TimeTextProps {
  value: string | null | undefined;
  /** relative：今天 14:30 / 昨天 / 12-01；date：只到天（到期日） */
  mode?: "relative" | "date";
  /** 值为空时的占位文案 */
  empty?: string;
}

export function TimeText({ value, mode = "relative", empty = "—" }: TimeTextProps) {
  if (!value) return <>{empty}</>;
  return (
    <span title={formatDateTime(value)}>
      {mode === "date" ? formatDate(value) : formatRelative(value)}
    </span>
  );
}
