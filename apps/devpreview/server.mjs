#!/usr/bin/env node
/**
 * 本地看板预览器（零依赖，仅用 Node 内置模块）。
 *
 * 直接读 server/data/workspace/<key>/{asset.json,index.html,sample_data.json}，
 * 注入 window.vibeQuery 后交给 iframe：
 *   demo 模式 = 只读 sample_data.json，毫秒级，不需要后端也不需要 Doris
 *   live 模式 = 转发到本地平台 /api/query，走网关注册表校验 + 行级权限 + 真实 Doris
 *
 * 文件一改 iframe 自动重载（轮询 mtime），本地确认满意后再走 save_version（上线到门户点）。
 *
 * 用法：node apps/devpreview/server.mjs [--port 5180] [--api http://127.0.0.1:8000]
 */
import fs from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "../..");
const WORKSPACE = path.join(ROOT, "server", "data", "workspace");

const argv = process.argv.slice(2);
const argOf = (name, fallback) => {
  const i = argv.indexOf(name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback;
};

const PORT = Number(argOf("--port", process.env.PREVIEW_PORT || 5180));
const API = argOf("--api", process.env.VIBE_API || "http://127.0.0.1:8000");
const USER = process.env.VIBE_USER || "dev-admin";
const KEY_RE = /^[A-Za-z0-9_-]+$/;

/* ---------------- 数据访问 ---------------- */

async function readJson(file) {
  return JSON.parse(await fs.readFile(file, "utf8"));
}

async function readOptional(file, fallback) {
  try {
    return JSON.parse(await fs.readFile(file, "utf8"));
  } catch {
    return fallback;
  }
}

function reportDir(key) {
  if (!KEY_RE.test(key)) throw new Error(`非法 report_key: ${key}`);
  return path.join(WORKSPACE, key);
}

async function listReports() {
  const entries = await fs.readdir(WORKSPACE, { withFileTypes: true });
  const out = [];
  for (const entry of entries) {
    if (!entry.isDirectory() || !KEY_RE.test(entry.name)) continue;
    const dir = path.join(WORKSPACE, entry.name);
    try {
      const [asset, htmlStat] = await Promise.all([
        readJson(path.join(dir, "asset.json")),
        fs.stat(path.join(dir, "index.html")),
      ]);
      const sample = await readOptional(path.join(dir, "sample_data.json"), {});
      out.push({
        key: entry.name,
        name: asset.name || entry.name,
        mtime: htmlStat.mtimeMs,
        queries: Object.keys(asset.queries || {}),
        models: asset.models || [],
        sampleRows: Object.fromEntries(
          Object.entries(sample.queries || {}).map(([k, v]) => [k, Array.isArray(v) ? v.length : 0]),
        ),
      });
    } catch {
      /* 缺 asset.json 或 index.html 的目录跳过 */
    }
  }
  return out.sort((a, b) => b.mtime - a.mtime);
}

/** 三个文件的 mtime，取最大，作为 iframe 重载信号 */
async function watchStamp(key) {
  const dir = reportDir(key);
  let stamp = 0;
  for (const name of ["asset.json", "index.html", "sample_data.json"]) {
    try {
      const st = await fs.stat(path.join(dir, name));
      stamp = Math.max(stamp, st.mtimeMs);
    } catch {
      /* 文件不存在忽略 */
    }
  }
  return stamp;
}

/* ---------------- 平台网关 ---------------- */

let cachedToken = { value: null, exp: 0 };

async function getToken() {
  if (cachedToken.value && Date.now() < cachedToken.exp) return cachedToken.value;
  const res = await fetch(`${API}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: USER }),
  });
  if (!res.ok) throw new Error(`平台登录失败 ${res.status}（确认 ${API} 已启动）`);
  const body = await res.json();
  cachedToken = { value: body.access_token, exp: Date.now() + 20 * 60 * 1000 };
  return cachedToken.value;
}

async function runQuery(payload) {
  const attempt = async () => {
    const token = await getToken();
    const res = await fetch(`${API}/api/query`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ ...payload, draft: true }),
    });
    const text = await res.text();
    let body;
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
    return { status: res.status, body };
  };

  const first = await attempt();
  // 网关 5xx 多为 Doris FE 偶发抖动，本地预览自动重试一次；4xx 不重试，直接暴露校验错误
  if (first.status < 500) return first;
  await new Promise((r) => setTimeout(r, 400));
  return attempt();
}

/* ---------------- 注入 ---------------- */

function bootScript({ key, mode, sample }) {
  const demoImpl = `function (queryId) {
      return Promise.resolve(((SAMPLE[queryId] || [])).slice());
    }`;
  const liveImpl = `function (queryId, params) {
      // draft:true 让网关读 workspace 下尚未保存为版本的 asset.json，改 SQL 立即生效（仍走全部校验）
      return fetch("/__query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ report_id: ${JSON.stringify(key)}, query_id: queryId, params: params || {}, draft: true })
      }).then(function (r) {
        return r.json().then(function (b) {
          if (!r.ok) {
            var d = b && b.detail ? (typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail)) : JSON.stringify(b);
            throw new Error(r.status + " " + d);
          }
          return b.rows || [];
        });
      }).catch(function (e) {
        banner("[vibeQuery] " + queryId + " 失败：" + e.message);
        throw e;
      });
    }`;

  return `<script>
(function () {
  var SAMPLE = ${JSON.stringify(sample)};
  window.__VIBE_PREVIEW__ = { report: ${JSON.stringify(key)}, mode: ${JSON.stringify(mode)} };

  function banner(msg) {
    var el = document.getElementById("__vibe_preview_err");
    if (!el) {
      el = document.createElement("div");
      el.id = "__vibe_preview_err";
      el.setAttribute("data-preview-error", "1");
      el.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:2147483647;background:#B3323F;color:#fff;" +
        "font:12px/1.6 Consolas,monospace;padding:6px 10px;max-height:30vh;overflow:auto;white-space:pre-wrap";
      document.documentElement.appendChild(el);
    }
    el.textContent = msg;
    return false;
  }
  window.__VIBE_PREVIEW_ERRORS__ = [];
  window.addEventListener("error", function (e) {
    window.__VIBE_PREVIEW_ERRORS__.push(String(e.message || e.error));
    banner("[JS 错误] " + (e.message || e.error));
  });
  window.addEventListener("unhandledrejection", function (e) {
    var msg = (e.reason && e.reason.message) || String(e.reason);
    window.__VIBE_PREVIEW_ERRORS__.push(msg);
    banner("[Promise 未捕获] " + msg);
  });

  window.vibeQuery = ${mode === "demo" ? demoImpl : liveImpl};
  // 平台内报表跳转：本地预览不路由，只提示目标 key，避免点了没反应
  window.vibeOpenReport = function (reportKey) {
    banner("[vibeOpenReport] 平台内跳转：" + reportKey + "（本地预览不打开目标报表）");
  };
  document.addEventListener("click", function (e) {
    var el = e.target;
    while (el && el !== document.body) {
      var key = el.getAttribute && el.getAttribute("data-vibe-report");
      if (key) {
        e.preventDefault();
        window.vibeOpenReport(key);
        return;
      }
      el = el.parentElement;
    }
  }, true);
})();
</script>`;
}

function renderReportHtml(html, opts) {
  const script = bootScript(opts);
  // 注入样式提示：本地预览的 DPR/字体与门户一致，不额外改样式，只加错误浮层
  return /<\/head>/i.test(html) ? html.replace(/<\/head>/i, `${script}</head>`) : script + html;
}

/* ---------------- 预览外壳页 ---------------- */

function shellHtml() {
  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>看板本地预览</title>
<style>
  :root { --primary:#0F1423; --blue:#4874CB; --line:#DDE2E9; --sub:#727A88; --bg:#F4F6F9; }
  * { margin:0; padding:0; box-sizing:border-box; }
  body { font:14px/1.5 "Microsoft YaHei",Arial,sans-serif; background:var(--bg); color:#333; height:100vh; display:flex; flex-direction:column; }
  header { display:flex; align-items:center; gap:10px; padding:9px 14px; background:#fff; border-bottom:2px solid var(--primary); flex-wrap:wrap; }
  header h1 { font-size:15px; color:var(--primary); }
  select, button, input { font:inherit; font-size:13px; border:1px solid var(--line); background:#fff; border-radius:5px; padding:5px 9px; }
  button { cursor:pointer; }
  button.primary { background:var(--blue); border-color:var(--blue); color:#fff; }
  .modes { display:flex; border:1px solid var(--line); border-radius:5px; overflow:hidden; }
  .modes button { border:0; border-radius:0; padding:5px 12px; color:var(--sub); }
  .modes button.on { background:var(--blue); color:#fff; }
  .spacer { margin-left:auto; }
  .state { font-size:12px; color:var(--sub); }
  .dot { display:inline-block; width:7px; height:7px; border-radius:50%; background:#75BD42; margin-right:5px; vertical-align:middle; }
  .dot.off { background:#C9CFD8; }
  main { flex:1; min-height:0; padding:10px; }
  iframe { width:100%; height:100%; border:1px solid var(--line); border-radius:8px; background:#fff; }
  /* 全屏模式：收掉工具栏，iframe 铺满视口 */
  body.bare header { display:none; }
  body.bare main { padding:0; }
  body.bare iframe { border:0; border-radius:0; }
</style>
</head>
<body>
<header>
  <h1>看板本地预览</h1>
  <select id="report" aria-label="选择看板"></select>
  <div class="modes" role="group" aria-label="数据模式">
    <button data-mode="demo">样例数据</button>
    <button data-mode="live">真实数据</button>
  </div>
  <button id="reload">刷新</button>
  <button id="full" class="primary" title="铺满屏幕，ESC 或再点一次退出">全屏</button>
  <span class="spacer"></span>
  <span class="state"><span class="dot" id="watchDot"></span><span id="watchText">监听中</span></span>
</header>
<main><iframe id="frame" allow="clipboard-write" title="看板预览"></iframe></main>

<script>
(function () {
  var params = new URLSearchParams(location.search);
  var state = {
    key: params.get("report") || "",
    mode: params.get("mode") === "live" ? "live" : "demo",
    bare: params.get("chrome") === "0",
    stamp: 0,
    reports: []
  };
  var frame = document.getElementById("frame");
  var sel = document.getElementById("report");
  var dot = document.getElementById("watchDot");
  var watchText = document.getElementById("watchText");

  function syncUrl() {
    var url = new URL(location.href);
    url.searchParams.set("report", state.key);
    url.searchParams.set("mode", state.mode);
    url.searchParams.set("chrome", state.bare ? "0" : "1");
    history.replaceState(null, "", url);
  }

  function load() {
    syncUrl();
    paint();
  }

  function paint() {
    frame.src = "/r/" + encodeURIComponent(state.key) + "?mode=" + state.mode + "&v=" + state.stamp;
  }

  function setMode(mode) {
    state.mode = mode;
    Array.prototype.forEach.call(document.querySelectorAll("[data-mode]"), function (b) {
      b.classList.toggle("on", b.getAttribute("data-mode") === mode);
    });
    load();
  }

  function loadReports() {
    return fetch("/__meta").then(function (r) { return r.json(); }).then(function (list) {
      state.reports = list;
      if (!list.length) {
        watchText.textContent = "workspace 下没有看板";
        dot.classList.add("off");
        return;
      }
      if (!state.key || !list.some(function (x) { return x.key === state.key; })) {
        state.key = list[0].key;
      }
      sel.innerHTML = list.map(function (x) {
        return '<option value="' + x.key + '"' + (x.key === state.key ? " selected" : "") + ">" +
          x.name + " (" + x.key + ")</option>";
      }).join("");
      load();
    });
  }

  sel.addEventListener("change", function () {
    state.key = sel.value;
    state.stamp = 0;
    load();
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-mode]"), function (b) {
    b.addEventListener("click", function () { setMode(b.getAttribute("data-mode")); });
  });
  document.getElementById("reload").addEventListener("click", function () {
    try {
      frame.contentWindow.location.reload();
    } catch (e) {
      paint();
    }
  });

  // 全屏：浏览器真全屏 + 收掉工具栏；退出后自动恢复
  var fullBtn = document.getElementById("full");
  function setBare(on) {
    state.bare = on;
    document.body.classList.toggle("bare", on);
    fullBtn.textContent = on ? "退出全屏" : "全屏";
  }
  fullBtn.addEventListener("click", function () {
    if (!state.bare) {
      if (document.documentElement.requestFullscreen) {
        document.documentElement.requestFullscreen().catch(function () {});
      }
      setBare(true);
    } else {
      if (document.fullscreenElement && document.exitFullscreen) {
        document.exitFullscreen().catch(function () {});
      }
      setBare(false);
    }
    syncUrl();
  });
  document.addEventListener("fullscreenchange", function () {
    if (!document.fullscreenElement) { setBare(false); syncUrl(); }
  });
  if (state.bare) setBare(true);

  // 轮询 mtime：文件改动后自动重载 iframe
  function poll() {
    if (!state.key) return;
    fetch("/__watch?key=" + encodeURIComponent(state.key))
      .then(function (r) { return r.json(); })
      .then(function (info) {
        dot.classList.remove("off");
        watchText.textContent = "监听中 · " + new Date(info.stamp).toLocaleTimeString("zh-CN");
        if (state.stamp && info.stamp !== state.stamp) {
          state.stamp = info.stamp;
          paint();
        } else if (!state.stamp) {
          state.stamp = info.stamp;
        }
      })
      .catch(function () {
        dot.classList.add("off");
        watchText.textContent = "预览服务异常";
      });
  }

  setMode(state.mode);
  loadReports();
  setInterval(poll, 800);
})();
</script>
</body>
</html>`;
}

/* ---------------- HTTP ---------------- */

function send(res, status, body, type = "text/plain; charset=utf-8") {
  res.writeHead(status, { "Content-Type": type, "Cache-Control": "no-store" });
  res.end(body);
}

function sendJson(res, status, data) {
  send(res, status, JSON.stringify(data), "application/json; charset=utf-8");
}

async function readBody(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  if (!chunks.length) return {};
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || "/", `http://127.0.0.1:${PORT}`);
  const pathname = url.pathname;

  try {
    if (pathname === "/" || pathname === "/index.html") {
      return send(res, 200, shellHtml(), "text/html; charset=utf-8");
    }

    if (pathname === "/__meta") {
      return sendJson(res, 200, await listReports());
    }

    if (pathname === "/__watch") {
      const key = url.searchParams.get("key") || "";
      return sendJson(res, 200, { key, stamp: await watchStamp(key) });
    }

    if (pathname === "/__query" && req.method === "POST") {
      const payload = await readBody(req);
      const { status, body } = await runQuery(payload);
      return sendJson(res, status, body);
    }

    const match = pathname.match(/^\/r\/([^/]+)$/);
    if (match) {
      const key = decodeURIComponent(match[1]);
      const dir = reportDir(key);
      const mode = url.searchParams.get("mode") === "live" ? "live" : "demo";
      const [html, sample] = await Promise.all([
        fs.readFile(path.join(dir, "index.html"), "utf8"),
        readOptional(path.join(dir, "sample_data.json"), {}),
      ]);
      const queries = sample && typeof sample === "object" ? sample.queries || {} : {};
      return send(
        res,
        200,
        renderReportHtml(html, { key, mode, sample: queries }),
        "text/html; charset=utf-8",
      );
    }

    send(res, 404, "not found");
  } catch (err) {
    send(res, 500, `预览服务错误：${err && err.message ? err.message : err}`);
  }
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`看板本地预览  http://127.0.0.1:${PORT}`);
  console.log(`  工作区  ${WORKSPACE}`);
  console.log(`  平台    ${API}`);
});
