"""vibe-bi MCP 服务器：看板开发工具，stdio 与平台内置远程 /mcp 共用一套实现。

工具本质是平台 HTTP API 的薄封装，令牌逐请求解析：

- 远程模式（挂载在平台 `/mcp`）：从请求头 `Authorization: Bearer vbt_...` 取令牌，
  平台地址用请求自身的 host。一个部署服务所有终端，客户端不用装 Python/插件。
- stdio 模式（本机单独运行）：从环境变量 `VIBE_TOKEN` / `VIBE_API_URL` 取。

工具清单：
- 工作区：list_reports / create_report / list_files / read_file / write_file
- 取数开发：list_connections / list_tables / describe_table / run_query（实时查数据连接元数据与试跑 SQL）
- 保存链：save_version（复用平台校验与审计；已上线报表保存即替换线上版本，新报表保存后仍下线）
- 预览：preview_url（草稿 + 样例数据，浏览器直接打开）
"""

from __future__ import annotations

import contextlib
import json
import os
from urllib.parse import urljoin

import httpx
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

DEFAULT_API_URL = os.environ.get("VIBE_API_URL", "http://127.0.0.1:8000").rstrip("/")


def _auth(ctx: Context | None) -> tuple[str, str]:
    """返回 (令牌, 平台地址)：远程请求逐请求取令牌，stdio 回退到环境变量。"""
    request = None
    if ctx is not None:
        with contextlib.suppress(Exception):
            request = ctx.request_context.request
    if request is not None:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        base = str(request.base_url).rstrip("/")
        return (token.strip() if scheme.lower() == "bearer" else ""), base
    return os.environ.get("VIBE_TOKEN", ""), DEFAULT_API_URL


def _request(
    ctx: Context, method: str, path: str, body: dict | None = None, params: dict | None = None
) -> dict:
    token, api_url = _auth(ctx)
    # 工具在 worker 线程执行，同步客户端不会阻塞事件循环
    # trust_env=False：平台内部调用不走系统代理，避免 NO_PROXY 里的非法 IPv6 写法让 httpx 报 InvalidURL
    url = urljoin(api_url + "/", path.lstrip("/"))
    headers = {"Authorization": f"Bearer {token}"}
    try:
        resp = httpx.request(
            method, url, headers=headers, json=body, params=params, timeout=120, trust_env=False
        )
    except httpx.HTTPError as exc:
        raise ToolError(f"无法连接平台 {api_url}：{exc}") from exc
    if resp.status_code >= 400:
        detail = resp.text
        # 非 JSON 错误体直接展示原文
        with contextlib.suppress(Exception):
            detail = resp.json().get("detail", detail)
        if resp.status_code == 401:
            raise ToolError(
                "令牌缺失、无效、已过期或已撤销：远程接入请在 MCP 配置的请求头里带 "
                "Authorization: Bearer <vbt_令牌>，令牌到平台门户「访问令牌」页生成；"
                "stdio 模式检查 VIBE_TOKEN。原始信息：" + str(detail)
            )
        if resp.status_code == 403:
            raise ToolError(
                "账号权限不足：令牌继承你账号的角色（查看者 / 开发者 / 管理员），"
                "请确认账号具备开发与保存权限。原始信息：" + str(detail)
            )
        raise ToolError(f"平台接口 {method} {path} 返回 {resp.status_code}: {detail}")
    return resp.json() if resp.content else {}


def create_server() -> MCPServer:
    """构造 MCP server；平台挂载与 stdio 启动各建一个独立实例。"""
    mcp = MCPServer(name="vibe-bi")

    @mcp.tool()
    def list_reports(ctx: Context) -> list[dict]:
        """列出当前用户可开发的看板清单（云端工作区）。"""
        return _request(ctx, "GET", "/api/workspace")

    @mcp.tool()
    def create_report(ctx: Context, report_key: str, name: str) -> dict:
        """新建看板（report_key 全小写字母/数字/下划线；name 为显示名称）。"""
        return _request(ctx, "POST", "/api/dashboards", {"report_key": report_key, "name": name})

    @mcp.tool()
    def list_files(ctx: Context, report_key: str) -> list[dict]:
        """列出某看板的云端文件（asset.json / index.html / sample_data.json）。"""
        return _request(ctx, "GET", f"/api/workspace/{report_key}/files")

    @mcp.tool()
    def read_file(ctx: Context, report_key: str, name: str) -> dict:
        """读取云端文件内容。name 仅限 asset.json / index.html / sample_data.json。"""
        return _request(ctx, "GET", f"/api/workspace/{report_key}/files/{name}")

    @mcp.tool()
    def write_file(ctx: Context, report_key: str, name: str, content: str) -> dict:
        """写入（覆盖）云端文件。name 仅限 asset.json / index.html / sample_data.json。"""
        return _request(
            ctx, "PUT", f"/api/workspace/{report_key}/files/{name}", {"content": content}
        )

    @mcp.tool()
    def list_connections(ctx: Context) -> dict:
        """列出可用的数据连接（名称/类型/默认库）：报表 SQL 的 connection 字段填其中的 name。

        不传 connection 的查询走默认连接；Doris 与 Oracle 连接并存时先用它确认连接名。
        """
        return _request(ctx, "GET", "/api/dev/connections")

    @mcp.tool()
    def list_tables(
        ctx: Context,
        database: str | None = None,
        keyword: str | None = None,
        connection: str | None = None,
    ) -> dict:
        """列出某数据连接里可访问的表（库名.表名 + 表注释）。

        connection 为连接名（不传走默认连接）；database 只看某个库/模式（如 dwd）；
        keyword 按表名模糊搜索。找取数表时先用它。
        """
        params = {
            k: v
            for k, v in {"database": database, "keyword": keyword, "connection": connection}.items()
            if v
        }
        return _request(ctx, "GET", "/api/dev/tables", params=params)

    @mcp.tool()
    def describe_table(ctx: Context, table: str, connection: str | None = None) -> dict:
        """查看表字段（名称/类型/是否可空/字段注释），table 写成 库名.表名（Oracle 为 模式.表）。"""
        params = {"connection": connection} if connection else None
        return _request(ctx, "GET", f"/api/dev/tables/{table}/columns", params=params)

    @mcp.tool()
    def run_query(
        ctx: Context, sql: str, limit: int = 200, connection: str | None = None
    ) -> dict:
        """试跑一条只读 SQL（单条、禁 DML/DDL、强制分页），返回列与行。

        connection 为连接名（不传走默认连接）；SQL 语法按连接类型适配
        （Doris 用 LIMIT，Oracle 用 FETCH FIRST）。真实权限由数据连接只读账号决定。
        """
        body: dict = {"sql": sql, "limit": limit}
        if connection:
            body["connection"] = connection
        return _request(ctx, "POST", "/api/dev/query", body)

    @mcp.tool()
    def save_version(ctx: Context, report_key: str, note: str | None = None) -> dict:
        """把云端工作区的 asset.json + index.html 上传保存为新版本。

        平台会校验取数契约并静态扫描页面，通过后追加快照并立即替换当前版本；
        已上线的报表保存后直接生效，新报表仍是下线，需要业务用户看到时到门户点「上线」。
        """
        manifest = _request(ctx, "GET", f"/api/workspace/{report_key}/files/asset.json")["content"]
        html = _request(ctx, "GET", f"/api/workspace/{report_key}/files/index.html")["content"]
        body: dict = {"manifest": json.loads(manifest), "html": html}
        if note:
            body["note"] = note
        return _request(ctx, "PUT", f"/api/dashboards/{report_key}/asset", body)

    @mcp.tool()
    def preview_url(ctx: Context, report_key: str) -> str:
        """返回草稿预览地址（5 分钟有效的临时票据，不暴露登录令牌）。"""
        body = _request(ctx, "POST", f"/api/workspace/{report_key}/preview-ticket")
        return body["url"]

    return mcp


def main() -> None:
    create_server().run()


if __name__ == "__main__":
    main()
