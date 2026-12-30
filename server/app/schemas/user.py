"""用户相关的请求/响应模型。"""

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    # 工号即登录名：唯一标识，登录时输入
    employee_id: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class CreateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 工号即登录名：建号必填、唯一，登录用它，也是按人做行级过滤的属性
    employee_id: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=128)
    # 一人一个角色：管理 > 开发 > 查看
    role: str = "viewer"
    # 行级数据范围（org_code 属性）；ALL 或逗号分隔的编码，缺省为 ALL
    data_scope: str | None = Field(default=None, max_length=256)


class UpdateUserRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    department: str | None = Field(default=None, max_length=128)
    # 工号即登录名：可改，但不能清空；改动会同步更新登录名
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


class UserOption(BaseModel):
    """可见范围搜索候选项：只暴露选人所需字段。"""

    id: int
    name: str
    employee_id: str
    department: str | None = None


class GroupPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    user_ids: list[int] = Field(default_factory=list)


class GroupOption(BaseModel):
    """选组候选项：用于可见范围弹窗展示组名与人数。"""

    id: int
    name: str
    member_count: int


class GroupItem(GroupOption):
    members: list[UserOption] = Field(default_factory=list)
