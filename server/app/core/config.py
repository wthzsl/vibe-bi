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
    debug: bool = True
    # debug 模式下自动授予 admin 的开发账号（登录名）及其初始密码；密码为空则不设密码
    dev_admin_username: str = "dev-admin"
    dev_admin_password: str = ""

    # 平台元数据库：开发期 SQLite，生产切 MySQL（如 mysql+aiomysql://user:pass@host/db）
    database_url: str = "sqlite+aiosqlite:///./vibe_bi.db"

    # 会话 JWT（生产环境必须通过环境变量注入 32 字节以上随机密钥）
    jwt_secret: str = "dev-secret-change-me-0123456789abcdef0123456789abcdef"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 120

    # Doris 数仓只读账号（网关键路径，生产由环境变量注入）
    doris_hosts: str = "127.0.0.1"
    doris_port: int = 9030
    doris_user: str = "readonly"
    doris_password: str = ""
    doris_database: str = "ods"

    # 查询网关护栏
    query_limit: int = 5000
    query_timeout_seconds: int = 30
    query_max_concurrency: int = 50
    cache_ttl_seconds: int = 60

    # 导出护栏：导出走流式分批读 + 分块回传，上限与超时都比交互查询宽
    export_limit: int = 100000
    export_batch_size: int = 2000
    export_timeout_seconds: int = 300

    # 版本留存：每次发布/回滚后，单条报表最多保留的历史版本数（含线上版本；<=0 = 不裁剪）
    version_retention: int = 5

    # dbt 项目与报表资源路径（相对 server/ 工作目录）
    dbt_project_path: str = "./dbt_project"
    reports_root: str = "../reports"
    whitelist_path: str = "../reports/metadata/whitelist.json"
    models_path: str = "../reports/metadata/models.json"
    # 服务端刷新白名单时允许的模型标签（dbt 访问权收在平台）
    dbt_index_tags: str = "ads,dws"
    # 云端工作区文件目录：看板文件由平台托管，开发者本地零依赖
    workspace_root: str = "./data/workspace"
    # 查询网关在库中找不到已发布配置时，是否回退到 reports/<id>/dashboard.json（仅开发/预览开）
    dashboard_file_fallback: bool = True

    # 浏览器端跨域白名单（门户 5173 / 预览 5174），生产用逗号分隔的正式域名
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"
    )

    # HTML 资产静态扫描允许的图表/资源 CDN 域名白名单（逗号分隔，默认空=拒绝一切外部域名）
    asset_external_allowlist: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


def cors_origin_list(settings: Settings | None = None) -> list[str]:
    """把逗号分隔的跨域白名单拆成列表。"""
    raw = (settings or get_settings()).cors_origins
    return [item.strip() for item in raw.split(",") if item.strip()]
