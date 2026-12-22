"""全局配置：统一从环境变量 / server/.env 读取，密码类配置不入仓库。"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "vibe-bi"
    # 启动时自动创建/提权开发管理员。仅本地开发显式开启；
    # 生产保持关闭，否则每次重启都会把已删除的账号重新建回来
    seed_dev_admin: bool = False
    # 自动授予 admin 的开发账号（工号即登录名）及其初始密码；密码为空则不设密码
    dev_admin_username: str = "dev-admin"
    dev_admin_password: str = ""

    # 平台元数据库：开发期 SQLite，生产切 MySQL（如 mysql+aiomysql://user:pass@host/db）
    database_url: str = "sqlite+aiosqlite:///./vibe_bi.db"

    # 会话 JWT（生产环境必须通过环境变量注入 32 字节以上随机密钥）
    jwt_secret: str = "dev-secret-change-me-0123456789abcdef0123456789abcdef"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 120
    # 数据连接密码加密密钥；留空时从 JWT_SECRET 派生，单独配置可避免换 JWT 密钥后已存密码解不开
    connection_secret: str = ""

    # 登录方式：逗号分隔，local（工号密码）/ wecom（企业微信）
    auth_providers: str = "local"
    # SSO 回调后跳回的门户地址（如 https://vibe-bi.example.com）
    frontend_base_url: str = "http://localhost:5173"

    # 企业微信自建应用（四项齐全且启用 wecom 时才对外开放）
    wecom_corp_id: str = ""
    wecom_agent_id: str = ""
    wecom_secret: str = ""
    # 后端回调完整地址，须落在企微可信域名内，如 https://bi.example.com/api/auth/oauth/wecom/callback
    wecom_redirect_uri: str = ""
    wecom_api_base: str = "https://qyapi.weixin.qq.com"
    # oauth = 企微内网页授权；qr = 浏览器扫码登录
    wecom_login_mode: str = "oauth"

    # 外部身份首次登录是否自动建号；角色只在建号时按映射/默认值确定，之后归平台管理
    sso_jit: bool = True
    sso_default_role: str = "viewer"
    # JSON 映射：部门名称或企微部门 ID → 平台角色，如 {"销售部":"viewer","数据组":"developer"}
    sso_role_map: str = ""

    # Doris 数仓只读账号（网关键路径，生产由环境变量注入）
    doris_hosts: str = "127.0.0.1"
    doris_port: int = 9030
    doris_user: str = "readonly"
    doris_password: str = ""
    doris_database: str = "ods"

    # 部门字典同步：查询 Doris 组织维表，结果需含 code、name 两列；空 = 未配置（同步接口不可用）
    departments_sync_sql: str = ""

    # 查询网关护栏
    query_limit: int = 5000
    query_timeout_seconds: int = 30
    query_max_concurrency: int = 50
    cache_ttl_seconds: int = 60

    # 导出护栏：导出走流式分批读 + 分块回传，上限与超时都比交互查询宽
    export_limit: int = 100000
    export_batch_size: int = 2000
    export_timeout_seconds: int = 300

    # 版本留存：每次保存/回滚后，单条报表最多保留的历史版本数（含当前版本；<=0 = 不裁剪）
    version_retention: int = 5

    # AI 点评护栏：发给模型的汇总行数上限、单次调用超时、并发上限
    insight_max_rows: int = 50
    insight_timeout_seconds: int = 60
    insight_max_concurrency: int = 4

    # 报表资源路径（相对 server/ 工作目录）；表/列元数据实时查 Doris，不再落本地快照
    reports_root: str = "../reports"
    # 云端工作区文件目录：看板文件由平台托管，开发者本地零依赖
    workspace_root: str = "./data/workspace"
    # 查询网关在库中找不到可用配置时，是否回退到 reports/<id>/dashboard.json（仅开发/预览开）
    dashboard_file_fallback: bool = True

    # 浏览器端跨域白名单（门户 5173 / 预览 5174），生产用逗号分隔的正式域名
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"
    )

    # HTML 资产静态扫描允许的图表/资源 CDN 域名白名单（逗号分隔，默认空=拒绝一切外部域名）
    asset_external_allowlist: str = ""

    # MCP 端点 /mcp 的 Host 白名单（逗号分隔，写「主机:端口」）。
    # 默认空 = 关闭 DNS 重绑定校验，适合办公网直连；挂公网域名时建议显式填写
    mcp_allowed_hosts: str = ""

    # 分享链接对外基地址（如 https://vibe-bi.example.com）；空 = 前端按门户当前来源拼。
    # 门户走明文 HTTP、分享链接走 HTTPS 的部署必须配置，否则复制出的链接会跟着门户变 http。
    share_base_url: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


def cors_origin_list(settings: Settings | None = None) -> list[str]:
    """把逗号分隔的跨域白名单拆成列表。"""
    raw = (settings or get_settings()).cors_origins
    return [item.strip() for item in raw.split(",") if item.strip()]
