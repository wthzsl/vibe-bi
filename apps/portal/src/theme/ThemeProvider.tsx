/**
 * 主题 Provider：明/暗切换 + antd ConfigProvider 注入。
 * 色板同时写成 :root 上的 --vb-* CSS 变量，供手写样式取色。
 */
import { App as AntApp, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { EmptyHint } from "../components/EmptyState";
import { buildAntdTheme } from "./antdTheme";
import { applyCssVars, readStoredMode, storeMode, type ThemeMode } from "./tokens";

interface ThemeContextValue {
  mode: ThemeMode;
  setMode: (mode: ThemeMode) => void;
  toggle: () => void;
}

// 默认值让 App 可以不包 ThemeProvider 单独渲染（单测场景），此时主题固定亮色
const ThemeContext = createContext<ThemeContextValue>({
  mode: "light",
  setMode: () => undefined,
  toggle: () => undefined,
});

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<ThemeMode>(() => {
    const initial = readStoredMode();
    // 首帧前落变量，避免暗色偏好下先闪一帧白底
    applyCssVars(initial);
    return initial;
  });

  useEffect(() => {
    applyCssVars(mode);
    storeMode(mode);
    const root = document.documentElement;
    root.dataset.theme = mode;
    root.style.colorScheme = mode;
  }, [mode]);

  const value = useMemo<ThemeContextValue>(
    () => ({
      mode,
      setMode,
      toggle: () => setMode((current) => (current === "dark" ? "light" : "dark")),
    }),
    [mode],
  );
  const themeConfig = useMemo(() => buildAntdTheme(mode), [mode]);

  return (
    <ThemeContext.Provider value={value}>
      <ConfigProvider
        locale={zhCN}
        theme={themeConfig}
        renderEmpty={() => <EmptyHint />}
      >
        <AntApp>{children}</AntApp>
      </ConfigProvider>
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
