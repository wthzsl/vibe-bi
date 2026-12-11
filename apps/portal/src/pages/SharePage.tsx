/**
 * 分享页（免登录只读）：给帆软报表目录等外部系统挂「外部链接」用，形如 /s/<token>。
 * 渲染当前上线版本的自包含 HTML；取数经 /api/shares/<token>/query，按生成人（开发者）的全量权限执行，
 * 页面不注入导出按钮（拿到链接的人不给下载）。
 */
import { Button, Spin, Typography } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { api, type SharedReport } from "../api";
import { useAuth } from "../auth";
import { BrandLogo } from "../components/BrandLogo";
import { EmptyState } from "../components/EmptyState";
import { buildSrcdoc, REPORT_KEY_PATTERN } from "../reportBridge";
import { formatDate } from "../time";
import { SPACE } from "../theme/layout";

const BAR_HEIGHT = 36;

function LinkOffIcon() {
  return (
    <svg
      width="38"
      height="38"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.3}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M9 17H7a5 5 0 0 1-.88-9.92" />
      <path d="M15 7h2a5 5 0 0 1 3.54 8.54" />
      <path d="M8 12h8" />
      <path d="M3 3l18 18" />
    </svg>
  );
}

export function SharePage() {
  const { token = "" } = useParams();
  const navigate = useNavigate();
  const { token: authToken } = useAuth();
  const [report, setReport] = useState<SharedReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    setReport(null);
    setError(null);
    api
      .getShare(token)
      .then((payload) => {
        if (alive) setReport(payload);
      })
      .catch((err: unknown) => {
        if (alive) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      alive = false;
    };
  }, [token]);

  const srcdoc = useMemo(() => (report ? buildSrcdoc(report.html, []) : ""), [report]);

  // 报表资产自带 h1 与业务徽标，顶栏再写一遍名字就成了「同一个标题出现两遍」；
  // 名字挪到浏览器标签页，页面内只留平台标识与只读状态
  useEffect(() => {
    if (!report) return;
    const previous = document.title;
    document.title = report.name;
    return () => {
      document.title = previous;
    };
  }, [report]);

  // 与登录页同一套桥接，只是取数改用分享口令（不需要登录态）
  useEffect(() => {
    async function onMessage(event: MessageEvent) {
      const data = event.data as {
        source?: string;
        type?: string;
        id?: string;
        queryId?: string;
        reportKey?: string;
        params?: Record<string, unknown>;
      } | null;
      const frame = frameRef.current;
      if (!frame || !data || data.source !== "vibe-bridge" || !report) return;
      if (event.source !== frame.contentWindow) return;
      if (data.type === "open-report") {
        // 分享页免登录，但平台内报表必须凭本人账号查看：未登录先去登录页，登录后回跳
        if (!REPORT_KEY_PATTERN.test(data.reportKey ?? "")) return;
        const target = `/dashboards/${data.reportKey}`;
        if (authToken) void navigate(target);
        else void navigate("/login", { state: { from: target } });
        return;
      }
      if (data.type !== "query") return;
      const reply = (payload: Record<string, unknown>) =>
        frame.contentWindow?.postMessage({ type: "vibe:query-result", ...payload }, "*");
      try {
        const rows = await api.shareQuery(
          token,
          report.report_key,
          data.queryId ?? "",
          data.params ?? {},
        );
        reply({ id: data.id, ok: true, rows });
      } catch (err: unknown) {
        reply({
          id: data.id,
          ok: false,
          error: err instanceof Error ? err.message : String(err),
        });
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [token, report, navigate, authToken]);

  if (error)
    return (
      <EmptyState
        minHeight="100vh"
        icon={<LinkOffIcon />}
        title="分享链接打不开"
        description="链接可能已失效、已过期，或地址不完整。如需查看，请联系报表负责人重新获取。"
      />
    );
  if (!report) return <Spin style={{ display: "block", margin: SPACE.xxl }} />;

  // 全屏只包 iframe（不含底部状态条）：浏览器 F11/Esc 仍然可用，与登录态体验一致
  const toggleFull = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else hostRef.current?.requestFullscreen().catch(() => undefined);
  };

  return (
    <div style={{ height: "100vh", display: "flex", flexDirection: "column" }}>
      {/* 全屏只包 iframe（不含底部状态条）：浏览器 F11/Esc 仍然可用，与登录态体验一致 */}
      <div
        ref={hostRef}
        className="vibe-share-host"
        style={{ position: "relative", flex: 1, minHeight: 0, background: "var(--vb-card)" }}
      >
        <iframe
          ref={frameRef}
          title={report.entry}
          srcDoc={srcdoc}
          sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
          style={{
            width: "100%",
            height: "100%",
            border: "none",
            display: "block",
            background: "var(--vb-card)",
          }}
        />
        <div
          className="vb-float-tools"
          style={{
            position: "absolute",
            top: "50%",
            right: SPACE.sm,
            transform: "translateY(-50%)",
            zIndex: 10,
          }}
        >
          <Button
            onClick={toggleFull}
            title="全屏（Esc 退出）"
            aria-label="全屏"
            style={{
              width: 38,
              height: 38,
              padding: 0,
              borderRadius: 19,
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <svg
              width="17"
              height="17"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M8 3H5a2 2 0 0 0-2 2v3" />
              <path d="M16 3h3a2 2 0 0 1 2 2v3" />
              <path d="M8 21H5a2 2 0 0 1-2-2v-3" />
              <path d="M16 21h3a2 2 0 0 0 2-2v-3" />
            </svg>
          </Button>
        </div>
      </div>
      {/* 状态条贴底：报表自身顶部已有标题，压在上面会和报表头打架 */}
      <div
        style={{
          height: BAR_HEIGHT,
          flex: "none",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: SPACE.md,
          padding: `0 ${SPACE.md}px`,
          background: "var(--vb-card)",
          borderTop: "1px solid var(--vb-border)",
        }}
      >
        <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
          <BrandLogo size={16} />
          <Typography.Text strong style={{ fontSize: 13 }}>
            Vibe-BI 报表平台
          </Typography.Text>
        </span>
        <Typography.Text type="secondary" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          分享链接 · 只读
          {report.expires_at ? ` · ${formatDate(report.expires_at)} 到期` : ""}
        </Typography.Text>
      </div>
    </div>
  );
}
