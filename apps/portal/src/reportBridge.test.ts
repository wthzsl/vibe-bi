import { describe, expect, it, vi } from "vitest";

import { buildSrcdoc } from "./reportBridge";

function runBridge(srcdoc: string, sent: Record<string, unknown>[]) {
  const script = /<script>([\s\S]*)<\/script>/.exec(srcdoc)?.[1] ?? "";
  expect(script).not.toBe("");
  // 注入的桥接脚本是纯 JS 字符串，测试需在新作用域执行它（照浏览器 iframe 的方式）
  // eslint-disable-next-line @typescript-eslint/no-implied-eval, @typescript-eslint/no-unsafe-call
  new Function("parent", script)({
    postMessage: (msg: Record<string, unknown>) => sent.push(msg),
  });
}

describe("reportBridge 注入的 AI 点评", () => {
  it("配置 insights 时挂点评按钮：点击发 insight 消息，回传结果后展示文本与免责声明", async () => {
    vi.useFakeTimers();
    document.body.innerHTML = "";
    const srcdoc = buildSrcdoc("<html><body><div id='app'></div></body></html>", [], {
      title: "经营点评",
    });
    const sent: Record<string, unknown>[] = [];
    runBridge(srcdoc, sent);
    vi.advanceTimersByTime(500);

    const btn = document.getElementById("vibe-insight-btn");
    expect(btn?.textContent).toBe("经营点评");
    btn!.click();
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ source: "vibe-bridge", type: "insight", params: {} });

    const body = document.querySelector(".vibe-insight-body");
    expect(body?.textContent).toBe("正在生成点评…");
    window.dispatchEvent(
      new MessageEvent("message", {
        data: { type: "vibe:insight-result", id: sent[0].id, ok: true, text: "示例点评文本" },
      }),
    );
    await Promise.resolve();
    expect(document.querySelector(".vibe-insight-body")?.textContent).toBe("示例点评文本");
    expect(document.querySelector(".vibe-insight-foot")?.textContent).toContain("AI 生成");

    // 页面也可直接调 window.vibeInsight 取点评文本
    const direct = (
      window as unknown as { vibeInsight: (p: unknown) => Promise<{ text: string }> }
    ).vibeInsight({ month: "2026-10" });
    const request = sent[sent.length - 1];
    expect(request).toMatchObject({ type: "insight", params: { month: "2026-10" } });
    window.dispatchEvent(
      new MessageEvent("message", {
        data: { type: "vibe:insight-result", id: request.id, ok: true, text: "直接调用点评" },
      }),
    );
    await expect(direct).resolves.toMatchObject({ text: "直接调用点评" });
    vi.useRealTimers();
  });

  it("不传 insight 配置（分享页）时不挂点评按钮", () => {
    vi.useFakeTimers();
    document.body.innerHTML = "";
    const srcdoc = buildSrcdoc("<html><body><div id='app'></div></body></html>", []);
    expect(srcdoc).toContain("var INSIGHT = null;");
    runBridge(srcdoc, []);
    vi.advanceTimersByTime(500);
    expect(document.getElementById("vibe-insight-btn")).toBeNull();
    vi.useRealTimers();
  });
});
