/**
 * 把设计 token 映射成 antd 5 的 ThemeConfig，全站只在这里改视觉。
 */
import { theme as antdTheme, type ThemeConfig } from "antd";

import { FONT_SANS, RADIUS, SHADOWS, hexPalette, type ThemeMode } from "./tokens";

export function buildAntdTheme(mode: ThemeMode): ThemeConfig {
  const c = hexPalette(mode);
  const isDark = mode === "dark";

  return {
    algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    token: {
      colorPrimary: c.primary,
      colorInfo: c.info,
      colorSuccess: c.success,
      colorWarning: c.warning,
      colorError: c.destructive,
      // 主色在暗色模式下接近白：按钮文字必须反色，否则白底白字
      colorTextLightSolid: c.primaryForeground,
      colorBgBase: c.background,
      colorBgContainer: c.card,
      colorBgLayout: c.background,
      colorBgElevated: c.popover,
      colorText: c.foreground,
      colorTextHeading: c.foreground,
      colorTextSecondary: c.textSecondary,
      colorTextTertiary: c.textMuted,
      colorTextQuaternary: c.textPlaceholder,
      colorTextPlaceholder: c.textPlaceholder,
      colorBorder: c.border,
      colorBorderSecondary: c.borderCard,
      colorFillAlter: c.secondary,
      colorFillTertiary: c.muted,
      borderRadius: RADIUS,
      borderRadiusLG: RADIUS + 2,
      borderRadiusSM: Math.max(RADIUS - 4, 4),
      fontFamily: FONT_SANS,
      boxShadow: SHADOWS[mode].card,
      boxShadowSecondary: SHADOWS[mode].hover,
      controlHeight: 34,
      wireframe: false,
    },
    components: {
      Layout: {
        headerBg: c.card,
        bodyBg: c.background,
        headerHeight: 56,
        headerPadding: "0 24px",
        footerBg: c.card,
      },
      Menu: {
        itemBg: "transparent",
        itemSelectedColor: c.foreground,
        itemHoverColor: c.foreground,
        horizontalItemSelectedColor: c.foreground,
        horizontalItemHoverColor: c.foreground,
        // 选中项已放大加粗当页面标题，指示线在 styles.css 里隐藏
        activeBarHeight: 2,
        itemBorderRadius: 6,
        itemHeight: 38,
      },
      Card: {
        borderRadiusLG: RADIUS + 2,
        colorBorderSecondary: c.borderCard,
        headerFontSize: 15,
      },
      Button: {
        primaryShadow: "none",
        fontWeight: 500,
        defaultShadow: "none",
      },
      Table: {
        headerBg: c.secondary,
        headerColor: c.textSecondary,
        borderColor: c.borderCard,
        rowHoverBg: c.muted,
      },
      Tabs: { itemSelectedColor: c.foreground, inkBarColor: c.foreground },
      Input: { activeBorderColor: c.ring, hoverBorderColor: c.ring },
      Select: { optionSelectedBg: c.muted },
      Modal: { headerBg: c.card, contentBg: c.card },
      Tag: { defaultBg: c.secondary, defaultColor: c.textSecondary },
    },
  };
}
