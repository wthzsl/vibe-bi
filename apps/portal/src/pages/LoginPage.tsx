/**
 * 登录页：工号密码登录（工号由管理员创建），生产替换为企微 OAuth 回调。
 */
import { Alert, Button, Card, Form, Input, Spin, Typography } from "antd";
import { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../auth";
import { LAYOUT, SPACE } from "../theme/layout";
import { useTheme } from "../theme/ThemeProvider";

/** 登录后落地页：开发者/管理员直接进工作台，业务用户进报表目录 */
function homePath(roles: string[]): string {
  return roles.includes("developer") || roles.includes("admin") ? "/workbench" : "/";
}

export function LoginPage() {
  const { token, profile, login } = useAuth();
  const { mode, toggle } = useTheme();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // 画像未就绪前等一等，避免已登录的开发者被错误地送到目录页
  if (token && !profile) return <Spin style={{ display: "block", margin: SPACE.xxl }} />;
  if (token && profile) return <Navigate to={homePath(profile.roles)} replace />;

  const onFinish = async (values: { employee_id: string; password: string }) => {
    setSubmitting(true);
    setError(null);
    try {
      const me = await login(values.employee_id.trim(), values.password);
      void navigate(homePath(me.roles), { replace: true });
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
        background: "var(--vb-background)",
        position: "relative",
      }}
    >
      <Button
        size="small"
        type="text"
        onClick={toggle}
        style={{ position: "absolute", top: SPACE.lg, right: SPACE.lg }}
      >
        {mode === "dark" ? "亮色" : "暗色"}
      </Button>
      <Card style={{ width: LAYOUT.authCardWidth }}>
        <Typography.Title level={4} style={{ marginTop: 0 }}>
          Vibe-BI 报表平台
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
          使用工号登录后查看报表。工号由管理员分配，忘记密码请联系管理员。
        </Typography.Paragraph>

        {error && (
          <Alert type="error" message={error} style={{ marginBottom: SPACE.md }} showIcon />
        )}

        <Form layout="vertical" onFinish={onFinish} initialValues={{ employee_id: "" }}>
          <Form.Item
            label="工号"
            name="employee_id"
            rules={[{ required: true, message: "请输入工号" }]}
          >
            <Input aria-label="工号" placeholder="如 EMP001" autoComplete="username" />
          </Form.Item>
          <Form.Item
            label="密码"
            name="password"
            rules={[{ required: true, message: "请输入密码" }]}
          >
            <Input.Password
              aria-label="密码"
              placeholder="请输入密码"
              autoComplete="current-password"
            />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
