/**
 * 报表托管入口：取当前版本的自包含 HTML 资产，放进 sandbox iframe；
 * 页面运行时通过 window.vibeQuery 桥接向父窗口请求数据，父窗口用已登录会话
 * 调 /api/query（行级权限/黑名单/LIMIT 全在平台侧），回传结果。浏览器永不提交 SQL。
 */
import { App, Button, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { api, ApiError, type AssetPayload } from "../api";
import { EmptyState } from "../components/EmptyState";
import { buildSrcdoc, type InsightConfig, REPORT_KEY_PATTERN } from "../reportBridge";
import { SPACE } from "../theme/layout";
import { ForbiddenPage } from "./ForbiddenPage";

interface ExportDef {
  enabled?: boolean;
  queries?: string[];
}

interface InsightDef {
  title?: string;
}

export function DashboardPage() {
  const { message } = App.useApp();
  const { reportKey = "" } = useParams();
  const navigate = useNavigate();
  const [asset, setAsset] = useState<AssetPayload | null>(null);
  const [error, setError] = useState<{ status: number; message: string } | null>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  // 失败后「重试」只递增这个计数，交给同一个加载 effect 重新拉取
  const [reload, setReload] = useState(0);

  const exportQueries = useMemo(() => {
    if (!asset) return [];
    const def = (asset.manifest?.export ?? {}) as ExportDef;
    return def.enabled ? (def.queries ?? []) : [];
  }, [asset]);

  const insight = useMemo<InsightConfig | null>(() => {
    if (!asset) return null;
    const def = asset.manifest?.insights as InsightDef | null | undefined;
    if (!def || typeof def !== "object") return null;
    return { title: def.title || "AI 点评" };
  }, [asset]);

  const srcdoc = useMemo(
    () => (asset ? buildSrcdoc(asset.html, exportQueries, insight) : ""),
    [asset, exportQueries, insight],
  );

  useEffect(() => {
    let alive = true;
    setAsset(null);
    setError(null);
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
    return () => {
      alive = false;
    };
  }, [reportKey, reload]);

  // 桥接：只受理来自本页 iframe 的请求，用父会话调 /api/query 再回传；
  // 导出请求同理，父窗口用已登录会话调 /api/export 生成 CSV 并触发下载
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
      if (!frame || !data || data.source !== "vibe-bridge") return;
      // 安全：仅回给发起请求的那个 iframe
      if (event.source !== frame.contentWindow) return;
      if (data.type === "open-report") {
        // 平台内跳转：沿用当前登录会话，目标报表的可见性由平台自己校验
        if (REPORT_KEY_PATTERN.test(data.reportKey ?? "")) {
          void navigate(`/dashboards/${data.reportKey}`);
        }
        return;
      }
      if (data.type === "export") {
        await handleExport(data.queryId ?? "", data.params ?? {});
        return;
      }
      if (data.type === "insight") {
        const replyInsight = (payload: Record<string, unknown>) =>
          frame.contentWindow?.postMessage({ type: "vibe:insight-result", ...payload }, "*");
        try {
          const result = await api.insight(reportKey, data.params ?? {});
          replyInsight({ id: data.id, ok: true, text: result.text, model: result.model });
        } catch (err: unknown) {
          replyInsight({
            id: data.id,
            ok: false,
            error: err instanceof Error ? err.message : String(err),
          });
        }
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
  }, [reportKey, navigate]);

  if (error?.status === 403) return <ForbiddenPage />;
  if (error)
    return (
      <EmptyState
        title="报表加载失败"
        description="报表暂时打不开，可能是网络波动或报表正在更新。稍后重试即可。"
        minHeight="var(--vb-content-height, calc(100vh - 56px))"
        actions={
          <>
            <Button onClick={() => setReload((current) => current + 1)}>重试</Button>
            <Button type="primary" onClick={() => void navigate("/")}>
              返回报表目录
            </Button>
          </>
        }
      />
    );
  // 报表加载 3~5 秒很正常，骨架屏比空白页更像「正在加载」而不是坏了
  if (!asset)
    return (
      <div
        aria-busy="true"
        aria-label="报表加载中"
        style={{
          padding: SPACE.xl,
          height: "var(--vb-content-height, calc(100vh - 56px))",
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
    // 报表资产自带标题区，门户不再叠标题；操作键做成半透明悬浮：
    // 返回目录放左下角避开报表顶部标题，全屏放右下角，悬停变清晰。
    <div
      ref={hostRef}
      className="vibe-report-host"
      style={{
        position: "relative",
        height: "var(--vb-content-height, calc(100vh - 56px))",
        background: "var(--vb-card)",
      }}
    >
      <iframe
        ref={frameRef}
        title={asset.entry}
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
        style={{ position: "absolute", left: SPACE.md, bottom: SPACE.md, zIndex: 10 }}
      >
        <Button
          onClick={() => void navigate("/")}
          title="返回报表目录"
          aria-label="返回报表目录"
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            height: 34,
            paddingInline: SPACE.md,
            borderRadius: 17,
          }}
        >
          <svg
            width="15"
            height="15"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M15 18l-6-6 6-6" />
          </svg>
          <span style={{ fontSize: 13 }}>返回目录</span>
        </Button>
      </div>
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
            aria-hidden="true"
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
