/**
 * 服务端时间统一按 UTC 下发（带 Z / +00:00，或裸时间按 UTC 解释），
 * 页面一律转本地时区展示。旧实现直接截字符串，国内用户看到的时间会早 8 小时。
 */

export function parseServerTime(value: string | null | undefined): Date | null {
  if (!value) return null;
  // 裸时间（无时区标记）按 UTC 解释：JS 原生会把它当本地时间
  const normalized = value.trim().replace(" ", "T");
  const zoned = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized) ? normalized : `${normalized}Z`;
  const date = new Date(zoned);
  return Number.isNaN(date.getTime()) ? null : date;
}

const pad2 = (value: number) => String(value).padStart(2, "0");

function clock(date: Date): string {
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function dayStamp(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

/** 完整时间，用于悬停提示 */
export function formatDateTime(value: string | null | undefined): string {
  const date = parseServerTime(value);
  return date ? `${dayStamp(date)} ${clock(date)}` : "—";
}

/** 只到天，用于到期日 */
export function formatDate(value: string | null | undefined): string {
  const date = parseServerTime(value);
  return date ? dayStamp(date) : "—";
}

/** 列表里的时间：刚发生用相对时间，当天/昨天用口语，更早用日期 */
export function formatRelative(value: string | null | undefined, now: Date = new Date()): string {
  const date = parseServerTime(value);
  if (!date) return "—";
  const diff = now.getTime() - date.getTime();
  if (diff < 0) {
    const ahead = -diff;
    if (ahead < 60_000) return "即将";
    if (ahead < 3_600_000) return `${Math.floor(ahead / 60_000)} 分钟后`;
    if (ahead < 86_400_000) return `${Math.floor(ahead / 3_600_000)} 小时后`;
    return `${Math.floor(ahead / 86_400_000)} 天后`;
  }
  if (diff < 60_000) return "刚刚";
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  const today = startOfDay(now);
  const thatDay = startOfDay(date);
  if (today === thatDay) return `今天 ${clock(date)}`;
  if (today - thatDay === 86_400_000) return `昨天 ${clock(date)}`;
  if (date.getFullYear() === now.getFullYear()) {
    return `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${clock(date)}`;
  }
  return dayStamp(date);
}
