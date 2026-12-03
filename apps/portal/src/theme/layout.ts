/**
 * 布局 token：间距栅格与页面尺寸常量。
 * 页面禁止再写 `padding: 24` 这类裸数字，一律从这里取值（配合 eslint 十六进制色禁令）。
 */
import { RADIUS } from "./tokens";

/** 4 倍数间距栅格 */
export const SPACE = {
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 24,
  xxl: 32,
} as const;

/** 页面级尺寸：内容最大宽度、页面留白、顶栏高、常用间隙 */
export const LAYOUT = {
  contentMaxWidth: 1080,
  pagePadding: SPACE.xl,
  headerHeight: 56,
  gap: SPACE.lg,
  sectionGap: SPACE.xl,
  /** 登录/授权类居中卡片的固定宽度 */
  authCardWidth: 360,
} as const;

export { RADIUS };
