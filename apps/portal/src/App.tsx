/**
 * 平台门户（M7）：登录 → 报表目录 → 报表渲染；管理页仅 admin；路由守卫含 403。
 * 另有一个免登录入口 /s/:token（分享链接，给帆软报表目录挂外部链接用）。
 */
import { Avatar, Button, Dropdown, Layout, Menu, Spin, Space, Typography } from "antd";
import type { MenuProps } from "antd";
import { Navigate, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import { AuthProvider, useAuth } from "./auth";
import { BrandLogo } from "./components/BrandLogo";
import { EmptyState } from "./components/EmptyState";
import { RoleTag } from "./components/RoleTag";
import { ThemeToggle } from "./components/ThemeToggle";
import { AdminPage } from "./pages/AdminPage";
import { CatalogPage } from "./pages/CatalogPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ForbiddenPage } from "./pages/ForbiddenPage";
import { LoginPage } from "./pages/LoginPage";
import { SharePage } from "./pages/SharePage";
import { TokensPage } from "./pages/TokensPage";
import { WorkbenchPage } from "./pages/WorkbenchPage";
import { LAYOUT, SPACE } from "./theme/layout";

function PortalLayout() {
  const { profile, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const isAdmin = profile?.roles.includes("admin") ?? false;
  // 开发者与管理员才有工作台（上手指引 + 我的作品）
  const canDevelop = isAdmin || (profile?.roles.includes("developer") ?? false);

  const items = [
    ...(canDevelop ? [{ key: "/workbench", label: "工作台" }] : []),
    { key: "/", label: "报表目录" },
    // 访问令牌只服务开发者/管理员，业务用户不需要也不该看到
    ...(canDevelop ? [{ key: "/tokens", label: "访问令牌" }] : []),
    ...(isAdmin ? [{ key: "/admin", label: "平台管理" }] : []),
  ];
  const selected = location.pathname.startsWith("/dashboards") ? "/" : location.pathname;

  // 姓名、角色、退出收进头像下拉：顶栏只留导航与一个账号入口，窄屏也不挤
  const userMenu: MenuProps = {
    items: [
      {
        key: "profile",
        disabled: true,
        label: (
          <Space direction="vertical" size={4}>
            <Typography.Text strong style={{ fontSize: 13 }}>
              {profile?.name}
            </Typography.Text>
            <Space size={4} wrap>
              {profile?.roles.map((role) => <RoleTag key={role} role={role} />)}
            </Space>
          </Space>
        ),
      },
      { type: "divider" },
      { key: "logout", label: "退出登录" },
    ],
    onClick: ({ key }) => {
      if (key === "logout") void logout();
    },
  };

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Header
        style={{
          background: "var(--vb-card)",
          borderBottom: "1px solid var(--vb-border)",
          padding: 0,
        }}
      >
        {/* 顶栏内容与 PageShell 同宽，保证品牌、导航与卡片同一条左对齐线 */}
        <div
          style={{
            maxWidth: LAYOUT.contentMaxWidth,
            margin: "0 auto",
            padding: `0 ${LAYOUT.pagePadding}px`,
            height: "100%",
            display: "flex",
            alignItems: "center",
            gap: SPACE.xl,
          }}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm }}>
            <BrandLogo size={20} />
            <Typography.Text strong style={{ fontSize: 16 }}>
              Vibe-BI 报表平台
            </Typography.Text>
          </span>
          <Menu
            className="vb-topnav"
            mode="horizontal"
            selectedKeys={[selected]}
            items={items}
            style={{ flex: 1, minWidth: 0, borderBottom: "none" }}
            // 点「报表目录」一律回目录列表（不再跳到上次看的报表）
            onClick={({ key }) => void navigate(key)}
          />
          <Space size={SPACE.sm}>
            <ThemeToggle />
            <Dropdown menu={userMenu} trigger={["click"]} placement="bottomRight">
              <Button
                type="text"
                aria-label="账号菜单"
                style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm, padding: "0 6px", height: 32 }}
              >
                <Avatar size={24} style={{ background: "var(--vb-brand)", fontSize: 12 }}>
                  {profile?.name?.trim().slice(0, 1) ?? "?"}
                </Avatar>
                <span className="vb-user-name" style={{ fontSize: 13 }}>
                  {profile?.name}
                </span>
              </Button>
            </Dropdown>
          </Space>
        </div>
      </Layout.Header>
      <Layout.Content
        style={{
          background: "var(--vb-background)",
          // 极淡的品牌晕染，延续登录页的星空底色，避免进首页后像换了个产品
          backgroundImage:
            "radial-gradient(1200px 360px at 50% -120px, var(--vb-canvas-glow), transparent 70%)",
        }}
      >
        <Outlet />
      </Layout.Content>
    </Layout>
  );
}

function RequireAuth() {
  const { token, profile } = useAuth();
  const location = useLocation();

  if (!token) return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  // 画像未就绪前不渲染子树，避免子页面因守卫重渲染而重复拉数据
  if (!profile) return <Spin style={{ display: "block", margin: SPACE.xxl }} />;
  return <PortalLayout />;
}

function RequireAdmin() {
  const { profile } = useAuth();
  if (!profile?.roles.includes("admin")) return <Navigate to="/403" replace />;
  return <Outlet />;
}

function RequireDeveloper() {
  const { profile } = useAuth();
  const canDevelop =
    (profile?.roles.includes("developer") ?? false) || (profile?.roles.includes("admin") ?? false);
  if (!canDevelop) return <Navigate to="/403" replace />;
  return <Outlet />;
}

function NotFound() {
  const navigate = useNavigate();
  return (
    <EmptyState
      title="页面不存在"
      description="地址可能输错了，或者页面已经被移除。"
      minHeight="70vh"
      actions={
        <>
          <Button onClick={() => window.history.back()}>返回上一页</Button>
          <Button type="primary" onClick={() => void navigate("/")}>
            返回报表目录
          </Button>
        </>
      }
    />
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/403" element={<ForbiddenPage />} />
      {/* 分享链接：免登录，路径里的 token 即访问凭证 */}
      <Route path="/s/:token" element={<SharePage />} />
      <Route element={<RequireAuth />}>
        <Route index element={<CatalogPage />} />
        <Route path="/dashboards/:reportKey" element={<DashboardPage />} />
        <Route element={<RequireDeveloper />}>
          <Route path="/tokens" element={<TokensPage />} />
          <Route path="/workbench" element={<WorkbenchPage />} />
        </Route>
        <Route element={<RequireAdmin />}>
          <Route path="/admin" element={<AdminPage />} />
        </Route>
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
}
