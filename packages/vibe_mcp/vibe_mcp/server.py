"""vibe-bi MCP 服务器：Qoder 云端看板开发插件。

通过平台 HTTP API 远程读写看板文件，开发者本地零依赖（不连 Doris、不连 dbt）：

- 工作区：list_reports / create_report / list_files / read_file / write_file
- 取数开发：list_tables / describe_table / run_query（实时查 Doris 元数据与试跑 SQL）
- 发布链：save_version / publish（复用平台校验与审计）
- 预览：preview_url（草稿 + 样例数据，浏览器直接打开）

环境变量（Qoder MCP 配置）：
- VIBE_API_URL：平台地址，如 http://127.0.0.1:8000
- VIBE_TOKEN：平台门户里生成的个人访问令牌（vbt_ 开头，带 scope）
"""

from __future__ import annotations

import contextlib
import json
import os
from urllib.parse import urljoin

import httpx
from mcp.server.mcpserver import MCPServer

mcp = MCPServer(name="vibe-bi")

API_URL = os.environ.get("VIBE_API_URL", "http://127.0.0.1:8000").rstrip("/")


def _headers() -> dict:
    token = os.environ.get("VIBE_TOKEN", "")
    return {"Authorization": f"Bearer {token}"}


def _request(
    method: str, path: str, body: dict | None = None, params: dict | None = None
) -> dict:
    url = urljoin(API_URL + "/", path.lstrip("/"))
    resp = httpx.request(
        method, url, headers=_headers(), json=body, params=params, timeout=120
    )
    if resp.status_code >= 400:
        detail = resp.text
        # 非 JSON 错误体直接展示原文
        with contextlib.suppress(Exception):
            detail = resp.json().get("detail", detail)
        if resp.status_code == 401:
            raise RuntimeError(
                "令牌无效、已过期或已撤销：请到平台门户「访问令牌」页重新生成，"
                "并更新 VIBE_TOKEN。原始信息：" + str(detail)
            )
        if resp.status_code == 403:
            raise RuntimeError(
                "令牌权限不足：请确认令牌已勾选所需范围"
                "（workspace:read / workspace:write / report:publish / dev:query）。"
                "原始信息：" + str(detail)
            )
        raise RuntimeError(f"平台接口 {method} {path} 返回 {resp.status_code}: {detail}")
    return resp.json() if resp.content else {}


@mcp.tool()
def list_reports() -> list[dict]:
    """列出当前用户可开发的看板清单（云端工作区）。"""
    return _request("GET", "/api/workspace")


@mcp.tool()
def create_report(report_key: str, name: str) -> dict:
    """新建看板（report_key 全小写字母/数字/下划线；name 为显示名称）。"""
    return _request("POST", "/api/dashboards", {"report_key": report_key, "name": name})


@mcp.tool()
def list_files(report_key: str) -> list[dict]:
    """列出某看板的云端文件（asset.json / index.html / sample_data.json）。"""
    return _request("GET", f"/api/workspace/{report_key}/files")


@mcp.tool()
def read_file(report_key: str, name: str) -> dict:
    """读取云端文件内容。name 仅限 asset.json / index.html / sample_data.json。"""
    return _request("GET", f"/api/workspace/{report_key}/files/{name}")


@mcp.tool()
def write_file(report_key: str, name: str, content: str) -> dict:
    """写入（覆盖）云端文件。name 仅限 asset.json / index.html / sample_data.json。"""
    return _request("PUT", f"/api/workspace/{report_key}/files/{name}", {"content": content})


@mcp.tool()
def list_tables(database: str | None = None, keyword: str | None = None) -> dict:
    """列出 Doris 可访问的表（库名.表名 + 表注释）。

    database 只看某个库（如 dwd）；keyword 按表名模糊搜索。找取数表时先用它。
    """
    params = {k: v for k, v in {"database": database, "keyword": keyword}.items() if v}
    return _request("GET", "/api/dev/tables", params=params)


@mcp.tool()
def describe_table(table: str) -> dict:
    """查看表字段（名称/类型/是否可空/字段注释），table 写成 库名.表名。"""
    return _request("GET", f"/api/dev/tables/{table}/columns")


@mcp.tool()
def run_query(sql: str, limit: int = 200) -> dict:
    """试跑一条只读 SQL（单条、禁 DML/DDL、强制 LIMIT），返回列与行。

    用于开发时确认表结构、口径与样例数据；真实权限由 Doris 只读账号决定。
    """
    return _request("POST", "/api/dev/query", {"sql": sql, "limit": limit})


@mcp.tool()
def save_version(report_key: str, note: str | None = None) -> dict:
    """把云端工作区的 asset.json + index.html 上传保存为新版本（不自动发布）。

    平台会校验取数契约并静态扫描页面，通过后追加版本快照。
    """
    manifest = _request("GET", f"/api/workspace/{report_key}/files/asset.json")["content"]
    html = _request("GET", f"/api/workspace/{report_key}/files/index.html")["content"]
    body: dict = {"manifest": json.loads(manifest), "html": html}
    if note:
        body["note"] = note
    return _request("PUT", f"/api/dashboards/{report_key}/asset", body)


@mcp.tool()
def publish(report_key: str, version_id: int | None = None) -> dict:
    """发布看板：把指定版本（默认最新）设为线上版本，业务用户即可访问。"""
    body: dict = {}
    if version_id is not None:
        body["version_id"] = version_id
    return _request("POST", f"/api/dashboards/{report_key}/publish", body)


@mcp.tool()
def preview_url(report_key: str) -> str:
    """返回草稿预览地址（5 分钟有效的临时票据，不暴露登录令牌）。"""
    body = _request("POST", f"/api/workspace/{report_key}/preview-ticket")
    return body["url"]


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
