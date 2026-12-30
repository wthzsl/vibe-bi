/**
 * 设计 token：语义色板与全局 CSS 变量（明/暗两套）。
 *
 * 取值借鉴自 SkillHub（科大讯飞开源，Apache-2.0）前端的 shadcn/ui 风格 HSL 变量，
 * 已按 vibe-bi 语义重命名；仅借鉴设计规范，组件实现全部复用 antd 5。
 * 原项目：https://github.com/iflytek/skillhub
 */

export type ThemeMode = "light" | "dark";

/** 语义色板：值为 HSL 三分量（如 "0 0% 13%"），与上游 token 一一对应 */
export interface Palette {
  background: string;
  foreground: string;
  card: string;
  cardForeground: string;
  popover: string;
  popoverForeground: string;
  primary: string;
  primaryForeground: string;
  secondary: string;
  secondaryForeground: string;
  muted: string;
  mutedForeground: string;
  accent: string;
  accentForeground: string;
  destructive: string;
  success: string;
  warning: string;
  info: string;
  border: string;
  borderCard: string;
  input: string;
  ring: string;
  textSecondary: string;
  textMuted: string;
  textPlaceholder: string;
}

const LIGHT: Palette = {
  // 主工作区用极浅灰画布，白卡与表格才有表面层级（#F8FAFC）
  background: "210 20% 98%",
  foreground: "0 0% 0%",
  card: "0 0% 100%",
  cardForeground: "0 0% 0%",
  popover: "0 0% 100%",
  popoverForeground: "0 0% 0%",
  primary: "0 0% 13%",
  primaryForeground: "0 0% 100%",
  secondary: "240 3% 97%",
  secondaryForeground: "0 0% 0%",
  muted: "240 3% 94%",
  mutedForeground: "0 0% 45%",
  accent: "214 70% 96%",
  accentForeground: "0 0% 7%",
  destructive: "0 55% 48%",
  success: "160 60% 28%",
  warning: "38 90% 50%",
  info: "217 75% 45%",
  border: "0 0% 92%",
  borderCard: "0 0% 94%",
  input: "240 3% 95%",
  ring: "0 0% 13%",
  textSecondary: "0 0% 45%",
  textMuted: "0 0% 38%",
  textPlaceholder: "0 0% 45%",
};

const DARK: Palette = {
  background: "0 0% 6%",
  foreground: "0 0% 94%",
  card: "0 0% 10%",
  cardForeground: "0 0% 94%",
  popover: "0 0% 11%",
  popoverForeground: "0 0% 94%",
  primary: "0 0% 94%",
  primaryForeground: "0 0% 6%",
  secondary: "0 0% 14%",
  secondaryForeground: "0 0% 90%",
  muted: "0 0% 18%",
  mutedForeground: "0 0% 68%",
  accent: "0 0% 22%",
  accentForeground: "0 0% 85%",
  destructive: "0 45% 48%",
  success: "160 50% 48%",
  warning: "38 90% 60%",
  info: "213 90% 70%",
  border: "0 0% 20%",
  borderCard: "0 0% 18%",
  input: "0 0% 16%",
  ring: "0 0% 85%",
  textSecondary: "0 0% 75%",
  textMuted: "0 0% 68%",
  textPlaceholder: "0 0% 55%",
};

export const PALETTES: Record<ThemeMode, Palette> = { light: LIGHT, dark: DARK };

export const FONT_SANS =
  '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", "Noto Sans SC", sans-serif';
export const FONT_MONO =
  '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';

/** 圆角基准：上游 --radius 为 .625rem */
export const RADIUS = 10;

/** 品牌标识色：单一蓝色渐变，只用于 logo，不参与语义色板 */
export const BRAND = {
  from: "hsl(232 100% 74%)",
  to: "hsl(233 99% 65%)",
} as const;

/** 空白画布：星空渐变 + 星点 + 品牌晕染，给登录浮层一个落点 */
export const CANVAS = {
  sky: {
    light: { from: "hsl(220 50% 99.5%)", to: "hsl(228 65% 97%)" },
    dark: { from: "hsl(231 48% 10%)", to: "hsl(238 32% 5%)" },
  },
  star: {
    light: "hsl(222 32% 46% / .32)",
    dark: "hsl(210 50% 92% / .9)",
  },
  starAccent: {
    light: "hsl(233 99% 65% / .4)",
    dark: "hsl(233 99% 78% / .95)",
  },
  glow: {
    light: "hsl(233 99% 65% / .10)",
    dark: "hsl(233 99% 65% / .16)",
  },
} as const;

export const SHADOWS: Record<ThemeMode, { card: string; hover: string }> = {
  light: {
    card: "0 1px 3px 0 rgb(0 0 0 / .04)",
    hover: "0 4px 12px 0 rgb(0 0 0 / .08)",
  },
  dark: {
    card: "0 1px 2px 0 rgb(0 0 0 / .3)",
    hover: "0 4px 12px 0 rgb(0 0 0 / .4)",
  },
};

/** HSL 三分量 → #rrggbb（antd 衍生色计算需要可解析的色值） */
export function hslToHex(triple: string): string {
  const matched = /^([\d.]+)\s+([\d.]+)%\s+([\d.]+)%$/.exec(triple.trim());
  if (!matched) return triple;
  const h = Number(matched[1]) / 360;
  const s = Number(matched[2]) / 100;
  const l = Number(matched[3]) / 100;
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  const p = 2 * l - q;
  const channel = (t: number) => {
    const x = t < 0 ? t + 1 : t > 1 ? t - 1 : t;
    const v =
      x < 1 / 6
        ? p + (q - p) * 6 * x
        : x < 1 / 2
          ? q
          : x < 2 / 3
            ? p + (q - p) * (2 / 3 - x) * 6
            : p;
    return Math.round(v * 255)
      .toString(16)
      .padStart(2, "0");
  };
  return `#${channel(h + 1 / 3)}${channel(h)}${channel(h - 1 / 3)}`;
}

export type HexPalette = Record<keyof Palette, string>;

/** 解析为 hex 色板，antd token 与内联样式都可直接使用 */
export function hexPalette(mode: ThemeMode): HexPalette {
  const raw = PALETTES[mode];
  return Object.fromEntries(
    Object.entries(raw).map(([key, value]) => [key, hslToHex(value)]),
  ) as HexPalette;
}

const cssVarName = (key: string) => `--vb-${key.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`;

/** 写入全局 CSS 变量（--vb-*），供非 antd 的手写样式取色 */
export function applyCssVars(mode: ThemeMode, root: HTMLElement = document.documentElement): void {
  const palette = hexPalette(mode);
  for (const [key, value] of Object.entries(palette))
    root.style.setProperty(cssVarName(key), value);
  root.style.setProperty("--vb-radius", `${RADIUS}px`);
  root.style.setProperty("--vb-font-sans", FONT_SANS);
  root.style.setProperty("--vb-font-mono", FONT_MONO);
  root.style.setProperty("--vb-shadow-card", SHADOWS[mode].card);
  root.style.setProperty("--vb-shadow-card-hover", SHADOWS[mode].hover);
  root.style.setProperty("--vb-brand", BRAND.to);
  root.style.setProperty("--vb-sky-from", CANVAS.sky[mode].from);
  root.style.setProperty("--vb-sky-to", CANVAS.sky[mode].to);
  root.style.setProperty("--vb-star", CANVAS.star[mode]);
  root.style.setProperty("--vb-star-accent", CANVAS.starAccent[mode]);
  root.style.setProperty("--vb-canvas-glow", CANVAS.glow[mode]);
}

export const THEME_STORAGE_KEY = "vibe-bi.theme";

/** 读取本地持久化的主题偏好，非法值回退到亮色 */
export function readStoredMode(
  storage: Pick<Storage, "getItem"> | undefined = safeStorage(),
): ThemeMode {
  try {
    return storage?.getItem(THEME_STORAGE_KEY) === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

export function storeMode(
  mode: ThemeMode,
  storage: Pick<Storage, "setItem"> | undefined = safeStorage(),
): void {
  try {
    storage?.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // 隐私模式下写入失败可忽略，主题仅在本次会话生效
  }
}

function safeStorage(): Storage | undefined {
  try {
    return typeof window === "undefined" ? undefined : window.localStorage;
  } catch {
    return undefined;
  }
}
