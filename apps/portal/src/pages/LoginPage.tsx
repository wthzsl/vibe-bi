/**
 * 登录页：开发期 Mock 登录（用户名即身份），生产替换为企微 OAuth 回调。
 */
import { Alert, Button, Card, Form, Input, Typography } from "antd";
import { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { useAuth } from "../auth";
import { LAYOUT, SPACE } from "../theme/layout";
import { useTheme } from "../theme/ThemeProvider";

export function LoginPage() {
  const { token, login } = useAuth();
  const { mode, toggle } = useTheme();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (token) return <Navigate to="/" replace />;

  const onFinish = async (values: { username: string }) => {
    setSubmitting(true);
    setError(null);
    try {
      await login(values.username.trim());
      void navigate("/", { replace: true });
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
          vibe-bi 报表平台
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
          使用公司账号登录后查看报表；未登录用户只能浏览演示数据。
        </Typography.Paragraph>

        {error && (
          <Alert type="error" message={error} style={{ marginBottom: SPACE.md }} showIcon />
        )}

        <Form layout="vertical" onFinish={onFinish} initialValues={{ username: "" }}>
          <Form.Item
            label="用户名"
            name="username"
            rules={[{ required: true, message: "请输入用户名" }]}
          >
            <Input aria-label="用户名" placeholder="如 dev-admin" autoComplete="username" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
