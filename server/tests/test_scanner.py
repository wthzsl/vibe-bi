"""HTML 资产静态扫描三规则的单测（v3 §3.3）。"""

from app.services.scanner import scan_asset_html

CLEAN = (
    "<html><body><div id='x'></div>"
    "<script>const el=document.getElementById('x');"
    "window.vibeQuery('q_sales', {start:'2026-10-01'}).then(r=>{el.textContent=r.length;});"
    "</script></body></html>"
)


def test_clean_html_passes() -> None:
    assert scan_asset_html(CLEAN, allowlist=set()) == []


def test_inline_numeric_array_rejected() -> None:
    html = "<script>const data=[1, 2, 3, 4, 5, 6];</script>"
    violations = scan_asset_html(html, allowlist=set())
    assert any("数据常量" in v for v in violations)


def test_small_array_allowed() -> None:
    # 少于 5 个连续数值不算数据常量（如 rgb/坐标三元组）
    html = "<script>const pt=[1, 2, 3];</script>"
    assert scan_asset_html(html, allowlist=set()) == []


def test_sql_select_from_rejected() -> None:
    html = "<script>var q = 'SELECT name FROM users';</script>"
    violations = scan_asset_html(html, allowlist=set())
    assert any("SQL" in v for v in violations)


def test_blocked_keyword_rejected() -> None:
    html = "<script>var q = 'DROP TABLE x';</script>"
    violations = scan_asset_html(html, allowlist=set())
    assert any("关键字" in v for v in violations)


def test_external_domain_rejected() -> None:
    html = "<img src='https://evil.com/a.png'>"
    violations = scan_asset_html(html, allowlist=set())
    assert any("外部域名" in v and "evil.com" in v for v in violations)


def test_allowlisted_domain_passes() -> None:
    html = "<script src='https://cdn.jsdelivr.net/chart.js'></script>"
    assert scan_asset_html(html, allowlist={"cdn.jsdelivr.net"}) == []


def test_protocol_relative_url_rejected() -> None:
    html = "<script>fetch('//tracker.io/log')</script>"
    violations = scan_asset_html(html, allowlist=set())
    assert any("外部域名" in v and "tracker.io" in v for v in violations)
