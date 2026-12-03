"""HTML 资产静态扫描：上传/发布前对自包含页面做红线校验（v3 §3.3）。

三条规则（命中即拒绝，返回违规说明列表，空=通过）：
- 拒内联数据常量：<script> 内出现连续 ≥5 个数值的数组字面量（数据必须走平台端点）
- 拒 SQL 片段：<script> 内出现 select...from 或 DML/DDL 关键字（浏览器永不提交 SQL）
- 拒外部域名：src/href/fetch 引用非白名单域名（默认全拒，图表库需自带或走允许 CDN）
"""

from __future__ import annotations

import re

from app.core.config import get_settings
from app.services.validator import BLOCKED_KEYWORDS

SCRIPT_BLOCK = re.compile(r"<script\b[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)
NUMERIC_ARRAY = re.compile(r"\[\s*-?\d+(?:\.\d+)?\s*(?:,\s*-?\d+(?:\.\d+)?\s*){4,}\]")
SELECT_FROM = re.compile(r"\bselect\b[\s\S]*?\bfrom\b", re.IGNORECASE)
JS_LINE_COMMENT = re.compile(r"//[^\n]*")
JS_BLOCK_COMMENT = re.compile(r"/\*[\s\S]*?\*/")
ABSOLUTE_URL = re.compile(r"https?:\\?/\\?/([A-Za-z0-9.\-]+)")
PROTOCOL_RELATIVE = re.compile(r"[\"'(]\s*(?<!:)//([A-Za-z0-9.\-]+)")


def _script_contents(html: str) -> list[str]:
    return SCRIPT_BLOCK.findall(html)


def _strip_js_comments(script: str) -> str:
    script = JS_BLOCK_COMMENT.sub(" ", script)
    return JS_LINE_COMMENT.sub(" ", script)


def _normalize_slashes(text: str) -> str:
    """把 JS 字符串里转义的 `\\/` 归一为 `/`，避免漏检被转义的 URL。"""
    return text.replace("\\/", "/")


def _external_hosts(html: str) -> set[str]:
    text = _normalize_slashes(html)
    hosts: set[str] = set()
    for host in ABSOLUTE_URL.findall(text):
        hosts.add(host.lower())
    for host in PROTOCOL_RELATIVE.findall(text):
        hosts.add(host.lower())
    return hosts


def scan_asset_html(html: str, allowlist: set[str] | None = None) -> list[str]:
    """扫描自包含 HTML，返回违规说明列表（空表示通过）。"""
    if allowlist is None:
        raw = get_settings().asset_external_allowlist
        allowlist = {h.strip().lower() for h in raw.split(",") if h.strip()}

    violations: list[str] = []
    scripts = _script_contents(html)

    # 规则一：内联数值数组常量
    for script in scripts:
        if NUMERIC_ARRAY.search(script):
            violations.append("页面内联了数据常量（连续数值数组），数据必须改由平台端点获取")
            break

    # 规则二：<script> 内出现 SQL 片段
    for script in scripts:
        stripped = _strip_js_comments(script)
        if SELECT_FROM.search(stripped):
            violations.append("页面脚本内出现 SQL 片段（select...from），浏览器永不提交 SQL")
            break
        hit = BLOCKED_KEYWORDS.search(stripped)
        if hit:
            violations.append(f"页面脚本内出现禁止的 SQL 关键字: {hit.group(0).upper()}")
            break

    # 规则三：外部域名引用
    for host in sorted(_external_hosts(html)):
        if host not in allowlist:
            violations.append(f"页面引用了外部域名: {host}（不在允许白名单内）")

    return violations
