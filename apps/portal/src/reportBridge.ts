/**
 * 报表 iframe 桥接脚本：门户页（登录态）与分享页（免登录）共用。
 *
 * 注入到 iframe 头部的脚本定义 window.vibeQuery，把取数请求转成 postMessage 交给父窗口；
 * 同时给导出类 query 注入图标式导出按钮（悬停可见，分享页传空数组即不出现）：
 *  - 锚点优先取报表资产里标了 data-vibe-export="queryId" 的容器；
 *  - 其次绑到触发该查询的图表卡片；都找不到则悬浮在报表右上角。
 *  - 记录每个 query 最近一次取数的 params，导出时带回父窗口 → 「按当前页面数据导出」。
 *  点击后经 postMessage 交回父窗口走平台 CSV 导出（sandbox iframe 内不能直接触发下载）。
 *
 * 平台内报表跳转：报表给链接标 data-vibe-report="report_key"（或调 window.vibeOpenReport），
 * 桥接拦下点击、交给父窗口用平台路由打开目标报表；普通链接不受影响，仍按外链白名单开新标签。
 */
export const BRIDGE_SCRIPT = `
<style>
.vibe-export-btn{position:absolute;top:-13px;right:12px;z-index:80;width:26px;height:26px;
  display:flex;align-items:center;justify-content:center;padding:0;opacity:0;pointer-events:none;
  border:1px solid #d0d7e2;background:#fff;border-radius:50%;cursor:pointer;
  box-shadow:0 2px 10px rgba(15,20,35,.12);transition:opacity .15s}
.vibe-export-btn svg{display:block}
.vibe-export-host{position:relative}
.vibe-export-host:hover .vibe-export-btn,.vibe-export-btn:focus-visible{opacity:1;pointer-events:auto}
</style>
<script>
(function () {
  var EXPORT_QUERIES = __VIBE_EXPORT_QUERIES__;
  var LAST_PARAMS = {};
  var PENDING = [];
  var ICON = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#345fad" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="3" x2="12" y2="15"/></svg>';
  function mount(btn, box) {
    if (box && box !== document.body) {
      if (getComputedStyle(box).position === "static") box.style.position = "relative";
      box.classList.add("vibe-export-host");
      box.appendChild(btn);
    } else {
      btn.style.position = "fixed";
      btn.style.top = "10px";
      btn.style.right = "12px";
      document.body.appendChild(btn);
    }
  }
  function bindExport(queryId) {
    if (EXPORT_QUERIES.indexOf(queryId) < 0) return;
    if (document.getElementById("vibe-export-" + queryId)) return;
    var btn = document.createElement("button");
    btn.id = "vibe-export-" + queryId;
    btn.className = "vibe-export-btn";
    btn.title = "导出";
    btn.setAttribute("aria-label", "导出");
    btn.innerHTML = ICON;
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      // 导出参数 = 该查询最近一次取数参数；报表可选提供 __vibeExportParams__ 钩子
      // 把当前筛选状态（如前端过滤的部门）补进参数，让服务端 SQL 谓词生效
      var params = LAST_PARAMS[queryId] || {};
      if (typeof window.__vibeExportParams__ === "function") {
        try { params = window.__vibeExportParams__(queryId, params); } catch (err) { /* 钩子失败用最近参数 */ }
      }
      parent.postMessage(
        { source: "vibe-bridge", type: "export", queryId: queryId, params: params },
        "*"
      );
    });
    // 锚点 1：报表资产显式声明 data-vibe-export="queryId" 的容器
    var box = document.querySelector('[data-vibe-export="' + queryId + '"]');
    if (box) { mount(btn, box); return; }
    // 锚点 2：触发这次查询的元素向上找最近的卡片容器
    var el = document.activeElement;
    while (el && el !== document.body) {
      if (/^(SECTION|ARTICLE|ASIDE)$/.test(el.tagName) || /(card|panel|box)/i.test(el.className || "")) {
        mount(btn, el); return;
      }
      el = el.parentElement;
    }
    // 锚点不到（如启动时的自动取数）：挂起，页面加载完后悬浮在右上角
    PENDING.push(btn);
  }
  function flushPending() {
    var list = PENDING; PENDING = [];
    list.forEach(function (btn) {
      if (!btn.parentNode) mount(btn, null);
    });
  }
  // 启动即给所有导出查询绑定按钮：q_export 只在导出时使用、页面不取数，
  // 不能依赖 vibeQuery 触发，否则明细卡的导出按钮永远不会出现
  function bindAll() {
    EXPORT_QUERIES.forEach(function (q) {
      try { bindExport(q); } catch (e) { /* 单个失败不影响其他 */ }
    });
    flushPending();
  }
  if (document.readyState === "complete") setTimeout(bindAll, 400);
  else window.addEventListener("load", function () { setTimeout(bindAll, 400); });
  window.vibeOpenReport = function (reportKey) {
    if (!reportKey) return;
    parent.postMessage({ source: "vibe-bridge", type: "open-report", reportKey: String(reportKey) }, "*");
  };
  // 平台内报表链接：拦截默认导航，交由父窗口路由；外链与报表内部链接不走这里
  document.addEventListener("click", function (e) {
    var el = e.target;
    while (el && el !== document.body) {
      var key = el.getAttribute && el.getAttribute("data-vibe-report");
      if (key) {
        e.preventDefault();
        e.stopPropagation();
        window.vibeOpenReport(key);
        return;
      }
      el = el.parentElement;
    }
  }, true);
  window.vibeQuery = function (queryId, params) {
    LAST_PARAMS[queryId] = params || {};
    try { bindExport(queryId); } catch (e) { /* 按钮绑定失败不影响取数 */ }
    return new Promise(function (resolve, reject) {
      var seq = (window.__vibeSeq = (window.__vibeSeq || 0) + 1);
      var id = "q" + seq;
      window.__vibePending = window.__vibePending || {};
      window.__vibePending[id] = { resolve: resolve, reject: reject };
      parent.postMessage(
        { source: "vibe-bridge", type: "query", id: id, queryId: queryId, params: params || {} },
        "*"
      );
    });
  };
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (!d || d.type !== "vibe:query-result") return;
    var p = (window.__vibePending || {})[d.id];
    if (!p) return;
    delete window.__vibePending[d.id];
    if (d.ok) p.resolve(d.rows || []);
    else p.reject(new Error(d.error || "查询失败"));
  });
})();
</script>`;

/** 平台内报表标识：只允许字母数字与 . _ -，避免拼出站外路径。 */
export const REPORT_KEY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

/** 拼出 iframe srcdoc：桥接脚本 + 自包含 HTML（报表内相对链接一律开新窗口） */
export function buildSrcdoc(html: string, exportQueries: string[]): string {
  const bridge = BRIDGE_SCRIPT.replace("__VIBE_EXPORT_QUERIES__", JSON.stringify(exportQueries));
  return `<base target="_blank">${bridge}${html}`;
}
