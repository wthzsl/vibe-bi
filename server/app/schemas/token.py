"""个人访问令牌的请求/响应模型。"""

from pydantic import BaseModel, ConfigDict, Field


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    # 令牌权限 = 持有人角色权限，不再单独选择
    # 默认 90 天；None 表示长期有效（上限 365 天由服务端限制）
    expires_days: int | None = Field(default=90, ge=1, le=365)


class TokenItem(BaseModel):
    id: int
    name: str
    display_prefix: str
    status: str
    expires_at: str | None = None
    last_used_at: str | None = None
    created_at: str | None = None


class McpConfig(BaseModel):
    """远程 MCP 服务器配置：直接粘进编辑器的 MCP 配置。"""

    type: str = "http"
    url: str
    headers: dict[str, str]


class TokenCreated(TokenItem):
    """创建响应：token 明文只在这一个响应里出现一次。"""

    token: str
    mcp_config: McpConfig


class PreviewTicket(BaseModel):
    url: str
    ticket: str
    expires_in: int
