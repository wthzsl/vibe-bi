/**
 * 登录页：工号密码登录（工号由管理员创建），生产替换为企微 OAuth 回调。
 */
import { Alert, Button, Card, Divider, Form, Input, Spin, Typography } from "antd";
import { useEffect, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { api, type AuthProviderInfo } from "../api";
import { SESSION_EXPIRED_KEY, useAuth } from "../auth";
import { BrandLogo } from "../components/BrandLogo";
import { Starfield } from "../components/Starfield";
import { ThemeToggle } from "../components/ThemeToggle";
import { LAYOUT, SPACE } from "../theme/layout";

/** 登录后落地页：开发者/管理员直接进工作台，业务用户进报表目录 */
function homePath(roles: string[]): string {
  return roles.includes("developer") || roles.includes("admin") ? "/workbench" : "/";
}

export function LoginPage() {
  const { token, profile, login, loginWithToken } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [providers, setProviders] = useState<AuthProviderInfo[] | null>(null);
  const [ssoLoading, setSsoLoading] = useState<string | null>(null);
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

  // SSO 回调：后端把 token 放在 URL fragment，读完立即清掉；同时拉取可用登录方式
  useEffect(() => {
    let cancelled = false;

    const hashToken = /(?:^#|&)token=([^&]+)/.exec(window.location.hash)?.[1];
    if (hashToken) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      setSubmitting(true);
      loginWithToken(decodeURIComponent(hashToken))
        .then((me) => navigate(from ?? homePath(me.roles), { replace: true }))
        .catch((err) => setError(err instanceof Error ? err.message : String(err)))
        .finally(() => setSubmitting(false));
    }

    const ssoError = new URLSearchParams(window.location.search).get("error");
    if (ssoError) setError(ssoError);

    api
      .authProviders()
      .then((list) => {
        if (!cancelled) setProviders(list);
      })
      .catch(() => {
        // 拿不到时退回工号密码表单，不让登录页整体不可用
      });

    return () => {
      cancelled = true;
    };
  }, [loginWithToken, navigate, from]);

  const passwordEnabled =
    providers === null || providers.some((provider) => provider.kind === "password");
  const ssoProviders = (providers ?? []).filter((provider) => provider.kind === "redirect");

  const startSso = async (code: string) => {
    setSsoLoading(code);
    setError(null);
    try {
      const { authorize_url } = await api.oauthAuthorize(code);
      window.location.href = authorize_url;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setSsoLoading(null);
    }
  };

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
        overflow: "hidden",
        backgroundColor: "var(--vb-background)",
        backgroundImage: [
          "radial-gradient(60% 55% at 50% 42%, var(--vb-canvas-glow), transparent 70%)",
          "linear-gradient(180deg, var(--vb-sky-from), var(--vb-sky-to))",
        ].join(", "),
      }}
    >
      <Starfield />
      <ThemeToggle style={{ position: "absolute", top: SPACE.xl, right: SPACE.xl }} />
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

        {passwordEnabled && (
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
        )}

        {ssoProviders.length > 0 && (
          <>
            {passwordEnabled && (
              <Divider plain style={{ margin: `${SPACE.lg}px 0 ${SPACE.md}px` }}>
                或
              </Divider>
            )}
            {ssoProviders.map((provider) => (
              <Button
                key={provider.code}
                block
                loading={ssoLoading === provider.code}
                onClick={() => void startSso(provider.code)}
                style={{ marginBottom: SPACE.sm }}
              >
                {provider.label}登录
              </Button>
            ))}
          </>
        )}
      </Card>
    </div>
  );
}
