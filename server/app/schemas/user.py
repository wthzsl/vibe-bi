"""用户相关的请求/响应模型。"""

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class CreateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(pattern=r"^[A-Za-z0-9._-]{2,64}$")
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=128)
    # 一人一个角色：管理 > 开发 > 查看
    role: str = "viewer"
    # 行级数据范围（org_code 属性）；ALL 或逗号分隔的编码，缺省为 ALL
    data_scope: str | None = Field(default=None, max_length=256)
    # 工号（employee_id 属性）：按人做行级过滤时用，可留空
    employee_id: str | None = Field(default=None, max_length=64)


class UpdateUserRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    department: str | None = Field(default=None, max_length=128)
    # 传空串表示清空工号
    employee_id: str | None = Field(default=None, max_length=64)


class ResetPasswordRequest(BaseModel):
    password: str = Field(min_length=8, max_length=128)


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
    attributes: dict[str, str] = {}


class UpdateRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str


class UpdateAttributesRequest(BaseModel):
    attributes: dict[str, str]


class RoleItem(BaseModel):
    id: int
    code: str
    name: str
