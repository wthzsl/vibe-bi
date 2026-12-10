/**
 * 主题切换按钮：登录页与门户顶栏共用同一套图标交互。
 */
import { Button } from "antd";
import type { CSSProperties } from "react";

import { useTheme } from "../theme/ThemeProvider";

function SunIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.42 1.42M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.42-1.42M17.66 6.34l1.41-1.41" />
    </svg>
  );
}

function MoonIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
    </svg>
  );
}

interface ThemeToggleProps {
  style?: CSSProperties;
}

export function ThemeToggle({ style }: ThemeToggleProps) {
  const { mode, toggle } = useTheme();
  return (
    <Button
      size="small"
      type="text"
      aria-label={mode === "dark" ? "切换到亮色" : "切换到暗色"}
      onClick={toggle}
      style={style}
    >
      {mode === "dark" ? <SunIcon /> : <MoonIcon />}
    </Button>
  );
}
