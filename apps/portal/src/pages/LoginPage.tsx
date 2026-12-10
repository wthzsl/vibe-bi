/**
 * 登录页：工号密码登录（工号由管理员创建），生产替换为企微 OAuth 回调。
 */
import { Alert, Button, Card, Form, Input, Spin, Typography } from "antd";
import { useEffect, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { SESSION_EXPIRED_KEY, useAuth } from "../auth";
import { BrandLogo } from "../components/BrandLogo";
import { LAYOUT, SPACE } from "../theme/layout";
import { useTheme } from "../theme/ThemeProvider";

/** 登录后落地页：开发者/管理员直接进工作台，业务用户进报表目录 */
function homePath(roles: string[]): string {
  return roles.includes("developer") || roles.includes("admin") ? "/workbench" : "/";
}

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

export function LoginPage() {
  const { token, profile, login } = useAuth();
  const { mode, toggle } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [expired] = useState(() => {
    try {
      return sessionStorage.getItem(SESSION_EXPIRED_KEY) === "1";
    } catch {
      return false;
    }
  });

  // 过期提示只展示一次，刷新后不再重复
  useEffect(() => {
    try {
      sessionStorage.removeItem(SESSION_EXPIRED_KEY);
    } catch {
      // 忽略
    }
  }, []);

  // 登录前想去的页面，登录成功后优先回去
  const from = (location.state as { from?: string } | null)?.from;

  // 画像未就绪前等一等，避免已登录的开发者被错误地送到目录页
  if (token && !profile)
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Spin />
      </div>
    );
  if (token && profile) return <Navigate to={from ?? homePath(profile.roles)} replace />;

  const onFinish = async (values: { employee_id: string; password: string }) => {
    setSubmitting(true);
    setError(null);
    try {
      const me = await login(values.employee_id.trim(), values.password);
      void navigate(from ?? homePath(me.roles), { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        position: "relative",
        backgroundColor: "var(--vb-background)",
        backgroundImage: [
          "linear-gradient(var(--vb-canvas-grid) 1px, transparent 1px)",
          "linear-gradient(90deg, var(--vb-canvas-grid) 1px, transparent 1px)",
          "radial-gradient(60% 55% at 50% 42%, var(--vb-canvas-glow), transparent 70%)",
        ].join(", "),
        backgroundSize: `${SPACE.xl}px ${SPACE.xl}px, ${SPACE.xl}px ${SPACE.xl}px, 100% 100%`,
      }}
    >
      <Button
        size="small"
        type="text"
        aria-label={mode === "dark" ? "切换到亮色" : "切换到暗色"}
        onClick={toggle}
        style={{ position: "absolute", top: SPACE.xl, right: SPACE.xl }}
      >
        {mode === "dark" ? <SunIcon /> : <MoonIcon />}
      </Button>
      <Card
        style={{
          width: `min(${LAYOUT.authCardWidth}px, calc(100vw - ${LAYOUT.pagePadding * 2}px))`,
          boxShadow: "var(--vb-shadow-card-hover)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: SPACE.sm,
            marginBottom: SPACE.xl,
          }}
        >
          <BrandLogo size={26} />
          <Typography.Title level={4} style={{ margin: 0 }}>
            Vibe-BI 报表平台
          </Typography.Title>
        </div>

        {expired && (
          <Alert
            type="warning"
            message="登录已过期，请重新登录"
            style={{ marginBottom: SPACE.md }}
            showIcon
          />
        )}

        {error && (
          <Alert type="error" message={error} style={{ marginBottom: SPACE.md }} showIcon />
        )}

        <Form layout="vertical" requiredMark={false} onFinish={onFinish}>
          <Form.Item
            label="工号"
            name="employee_id"
            style={{ marginBottom: SPACE.lg }}
            rules={[{ required: true, message: "请输入工号" }]}
          >
            <Input aria-label="工号" placeholder="请输入工号" autoComplete="username" autoFocus />
          </Form.Item>
          <Form.Item
            label="密码"
            name="password"
            style={{ marginBottom: SPACE.lg }}
            rules={[{ required: true, message: "请输入密码" }]}
          >
            <Input.Password
              aria-label="密码"
              placeholder="请输入密码"
              autoComplete="current-password"
            />
          </Form.Item>
          <Button
            type="primary"
            htmlType="submit"
            block
            loading={submitting}
            style={{ marginTop: SPACE.sm }}
          >
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
