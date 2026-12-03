"""用户相关的请求/响应模型。"""

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserProfile(BaseModel):
    id: int
    name: str
    external_id: str
    department: str | None = None
    roles: list[str] = []
    attributes: dict[str, str] = {}


class UserListItem(BaseModel):
    id: int
    name: str
    external_id: str
    department: str | None = None
    status: str
    roles: list[str] = []


class UpdateRolesRequest(BaseModel):
    roles: list[str]


class UpdateAttributesRequest(BaseModel):
    attributes: dict[str, str]


class RoleItem(BaseModel):
    id: int
    code: str
    name: str
