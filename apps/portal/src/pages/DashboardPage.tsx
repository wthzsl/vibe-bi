/**
 * 报表托管入口：取发布版自包含 HTML 资产，放进 sandbox iframe；
 * 页面运行时通过 window.vibeQuery 桥接向父窗口请求数据，父窗口用已登录会话
 * 调 /api/query（行级权限/黑名单/LIMIT 全在平台侧），回传结果。浏览器永不提交 SQL。
 */
import { Alert, App, Button, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { api, ApiError, type AssetPayload } from "../api";
import { buildSrcdoc } from "../reportBridge";
import { LAYOUT, SPACE } from "../theme/layout";
import { ForbiddenPage } from "./ForbiddenPage";

interface ExportDef {
  enabled?: boolean;
  queries?: string[];
}

export function DashboardPage() {
  const { message } = App.useApp();
  const { reportKey = "" } = useParams();
  const navigate = useNavigate();
  const [asset, setAsset] = useState<AssetPayload | null>(null);
  const [error, setError] = useState<{ status: number; message: string } | null>(null);
  // 草稿预览：作者/管理员打开未发布报表时，右侧工具键常驻并给出发布入口
  const [isDraft, setIsDraft] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);

  const exportQueries = useMemo(() => {
    if (!asset) return [];
    const def = (asset.manifest?.export ?? {}) as ExportDef;
    return def.enabled ? (def.queries ?? []) : [];
  }, [asset]);

  const srcdoc = useMemo(
    () => (asset ? buildSrcdoc(asset.html, exportQueries) : ""),
    [asset, exportQueries],
  );

  useEffect(() => {
    let alive = true;
    setAsset(null);
    setError(null);
    setIsDraft(false);
    api
      .getAsset(reportKey)
      .then((payload) => {
        if (alive) setAsset(payload);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setError({
          status: err instanceof ApiError ? err.status : 500,
          message: err instanceof Error ? err.message : String(err),
        });
      });
    api
      .getDashboard(reportKey)
      .then((detail) => {
        if (alive) setIsDraft(detail.status === "active" && detail.current_version == null);
      })
      .catch(() => {
        // 详情失败不影响预览主体，发布入口保持隐藏
      });
    return () => {
      alive = false;
    };
  }, [reportKey]);

  // 桥接：只受理来自本页 iframe 的请求，用父会话调 /api/query 再回传；
  // 导出请求同理，父窗口用已登录会话调 /api/export 生成 CSV 并触发下载
  useEffect(() => {
    async function onMessage(event: MessageEvent) {
      const data = event.data as {
        source?: string;
        type?: string;
        id?: string;
        queryId?: string;
        params?: Record<string, unknown>;
      } | null;
      const frame = frameRef.current;
      if (!frame || !data || data.source !== "vibe-bridge") return;
      // 安全：仅回给发起请求的那个 iframe
      if (event.source !== frame.contentWindow) return;
      if (data.type === "export") {
        await handleExport(data.queryId ?? "", data.params ?? {});
        return;
      }
      if (data.type !== "query") return;
      const reply = (payload: Record<string, unknown>) =>
        frame.contentWindow?.postMessage({ type: "vibe:query-result", ...payload }, "*");
      try {
        const rows = await api.query(reportKey, data.queryId ?? "", data.params ?? {});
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
  }, [reportKey]);

  if (error?.status === 403) return <ForbiddenPage />;
  if (error)
    return <Alert type="error" showIcon message={error.message} style={{ margin: SPACE.xl }} />;
  // 报表加载 3~5 秒很正常，骨架屏比空白页更像「正在加载」而不是坏了
  if (!asset)
    return (
      <div
        aria-busy="true"
        aria-label="报表加载中"
        style={{
          padding: SPACE.xl,
          height: `calc(100vh - ${LAYOUT.headerHeight}px)`,
          overflow: "hidden",
        }}
      >
        <Skeleton active title paragraph={{ rows: 12 }} />
      </div>
    );

  const toggleFull = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else hostRef.current?.requestFullscreen().catch(() => message.error("浏览器拒绝了全屏请求"));
  };

  async function publish() {
    setPublishing(true);
    try {
      await api.publish(reportKey);
      setIsDraft(false);
      message.success("已发布上线，业务同事现在可以看到");
    } catch (err: unknown) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setPublishing(false);
    }
  }

  async function handleExport(queryId: string, params: Record<string, unknown>) {
    if (!queryId) return;
    // 大数据量导出要几秒到几十秒，必须给反馈（流式回传期间一直保持）
    const tip = "export-progress";
    message.open({ key: tip, type: "loading", content: "正在生成导出文件…", duration: 0 });
    try {
      const blob = await api.exportCsv(reportKey, queryId, params);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${reportKey}_${queryId}.csv`;
      a.click();
      URL.revokeObjectURL(url);
      message.open({ key: tip, type: "success", content: "导出已完成", duration: 2 });
    } catch (err: unknown) {
      message.open({
        key: tip,
        type: "error",
        content: err instanceof Error ? err.message : String(err),
        duration: 3,
      });
    }
  }

  return (
    // 满屏托管：不再套页面标题栏，报表资产本身带标题；高度扣除门户顶栏 64px，
    // 否则 100vh 会把报表底部顶出屏幕出现整页滚动条
    <div
      ref={hostRef}
      className="vibe-report-host"
      style={{
        position: "relative",
        height: `calc(100vh - ${LAYOUT.headerHeight}px)`,
        background: "var(--vb-card)",
      }}
    >
      <style>
        {
          // 工具键默认半透明常显：业务用户悬停前也能找到「返回目录 / 全屏」，
          // 全屏后隐藏（按 Esc 退出）
          ".vibe-report-tools{opacity:.65;transition:opacity .15s}" +
            ".vibe-report-host:hover .vibe-report-tools{opacity:1}" +
            ".vibe-report-host:fullscreen .vibe-report-tools{opacity:0 !important;pointer-events:none}"
        }
      </style>
      <iframe
        ref={frameRef}
        title={asset.entry}
        srcDoc={srcdoc}
        sandbox="allow-scripts"
        style={{
          width: "100%",
          height: "100%",
          border: "none",
          display: "block",
          background: "var(--vb-card)",
        }}
      />
      <div
        className="vibe-report-tools"
        style={{
          position: "absolute",
          top: "50%",
          right: 2,
          transform: "translateY(-50%)",
          zIndex: 10,
          display: "flex",
          flexDirection: "column",
          gap: SPACE.sm,
          // 草稿预览时工具键常驻，避免发布入口藏在悬停里
          opacity: isDraft ? 1 : undefined,
        }}
      >
        {isDraft && (
          <Button
            size="small"
            type="primary"
            loading={publishing}
            title="发布上线"
            aria-label="发布上线"
            onClick={() => void publish()}
            style={{ padding: "0 8px", height: 26, fontSize: 12 }}
          >
            发布
          </Button>
        )}
        <Button
          size="small"
          onClick={() => void navigate("/")}
          title="返回报表目录"
          aria-label="返回报表目录"
          style={{
            padding: 0,
            width: 26,
            height: 26,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M4 6h16" />
            <path d="M4 12h16" />
            <path d="M4 18h16" />
          </svg>
        </Button>
        <Button
          size="small"
          onClick={toggleFull}
          title="全屏（Esc 退出）"
          aria-label="全屏"
          style={{
            padding: 0,
            width: 26,
            height: 26,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <svg
            width="13"
            height="13"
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
  );
}
