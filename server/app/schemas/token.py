"""个人访问令牌的请求/响应模型。"""

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_SCOPES = ["workspace:read", "workspace:write"]


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    # 默认只给读写工作区；发布需要显式勾选
    scopes: list[str] = Field(default_factory=lambda: list(DEFAULT_SCOPES))
    # 默认 90 天；None 表示长期有效（上限 365 天由服务端限制）
    expires_days: int | None = Field(default=90, ge=1, le=365)


class TokenItem(BaseModel):
    id: int
    name: str
    display_prefix: str
    scopes: list[str]
    status: str
    expires_at: str | None = None
    last_used_at: str | None = None
    created_at: str | None = None


class TokenCreated(TokenItem):
    """创建响应：token 明文只在这一个响应里出现一次。"""

    token: str
    mcp_env: dict[str, str]


class PreviewTicket(BaseModel):
    url: str
    ticket: str
    expires_in: int
