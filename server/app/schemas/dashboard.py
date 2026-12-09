"""报表资产 manifest 模型：唯一权威定义，导出 JSON Schema 给 skill 使用。

设计约束（v3 资产化）：
- 报表 = 自包含 HTML 资产 + 本 manifest；布局 / 主题 / 组件全部下沉到 HTML，manifest 不描述
- queries 仍是唯一 SQL 出处（绑在报表定义里），浏览器只发 query_id + params，永不提交 SQL
- models 声明本报表引用的表；每条 SQL 抽出的表必须 ⊆ models（表能否真正查到由 Doris 只读账号决定）
- row_filters 声明行级过滤字段与用户属性来源，由网关注入
- export 只按 query_id 导出（第一版仅 CSV），列名走 column_labels
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.validator import TABLE_REF, strip_comments

IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
REPORT_KEY = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
ATTR_SOURCE = re.compile(r"^user\.attribute\.[A-Za-z_][A-Za-z0-9_]*$")
ENTRY_NAME = re.compile(r"^[\w.\-]+\.(html|htm)$", re.IGNORECASE)


def _extract_tables(sql: str) -> set[str]:
    """从 SQL 抽出引用表名（去注释后按 from/join 匹配）。"""
    cleaned = strip_comments(sql)
    tables: set[str] = set()
    for match in TABLE_REF.finditer(cleaned):
        name = match.group(1).strip().strip('`"')
        if name:
            tables.add(name)
    return tables


class QueryDef(BaseModel):
    """一条受控查询：SQL 模板 + 声明的参数 + 缓存时长。"""

    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=5, max_length=20000)
    params: list[str] = Field(default_factory=list)
    cache_ttl: int = Field(default=60, ge=0, le=3600)


class RowFilterDef(BaseModel):
    """行级过滤：SQL 里写 {{row_filter:field}}，网关按用户属性参数化注入。"""

    model_config = ConfigDict(extra="forbid")

    field: str
    source: str

    @field_validator("field")
    @classmethod
    def _check_field(cls, value: str) -> str:
        if not IDENTIFIER.match(value):
            raise ValueError(f"行级过滤字段必须是标识符: {value}")
        return value

    @field_validator("source")
    @classmethod
    def _check_source(cls, value: str) -> str:
        if not ATTR_SOURCE.match(value):
            raise ValueError(f"行级过滤来源格式应为 user.attribute.<key>: {value}")
        return value


class ExportDef(BaseModel):
    """导出：只按 query_id 导出，列名走中文表头映射（第一版仅 CSV）。"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    queries: list[str] = Field(default_factory=list)
    column_labels: dict[str, str] = Field(default_factory=dict)


class DashboardConfig(BaseModel):
    """一张报表的资产 manifest（存进 dashboard_versions.config_json）。

    只描述「能拿到什么数据」，不描述「怎么画」；页面布局由端侧 HTML 自由实现。
    """

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    entry: str = Field(default="index.html", max_length=128)
    models: list[str] = Field(default_factory=list)
    queries: dict[str, QueryDef] = Field(min_length=1)
    row_filters: list[RowFilterDef] = Field(default_factory=list)
    export: ExportDef = Field(default_factory=ExportDef)

    @field_validator("queries")
    @classmethod
    def _check_query_ids(cls, value: dict[str, QueryDef]) -> dict[str, QueryDef]:
        for key in value:
            if not IDENTIFIER.match(key):
                raise ValueError(f"query id 必须是标识符: {key}")
        return value

    @field_validator("entry")
    @classmethod
    def _check_entry(cls, value: str) -> str:
        if "/" in value or "\\" in value or ".." in value:
            raise ValueError(f"entry 必须是安全的文件名，不含路径分隔: {value}")
        if not ENTRY_NAME.match(value):
            raise ValueError(f"entry 必须是 .html 文件名: {value}")
        return value

    @model_validator(mode="after")
    def _check_references(self) -> DashboardConfig:
        fields = [rf.field for rf in self.row_filters]
        if len(set(fields)) != len(fields):
            raise ValueError("行级过滤字段重复")

        model_set = set(self.models)
        declared_row_fields = set(fields)

        for query_id, query in self.queries.items():
            # ① SQL 引用的表必须已登记在 models
            for table in _extract_tables(query.sql):
                if table not in model_set:
                    raise ValueError(f"query {query_id} 引用了未在 models 登记的表: {table}")
            # ③ 行级过滤字段与普通参数占位符必须声明
            for field in re.findall(r"\{\{\s*row_filter:(\w+)\s*\}\}", query.sql):
                if field not in declared_row_fields:
                    raise ValueError(f"query {query_id} 使用了未声明的行级过滤字段: {field}")
            for param in re.findall(r"\{\{\s*(\w+)\s*\}\}", query.sql):
                if param not in query.params:
                    raise ValueError(f"query {query_id} 的占位符未在 params 声明: {param}")

        # export 只能引用已存在的 query
        for key in self.export.queries:
            if key not in self.queries:
                raise ValueError(f"导出列表引用了不存在的 query: {key}")
        return self


# 语义别名：manifest 是报表资产的定义层
AssetManifest = DashboardConfig


class DashboardCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_key: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    folder_id: int | None = None
    config: DashboardConfig | None = None

    @field_validator("report_key")
    @classmethod
    def _check_key(cls, value: str) -> str:
        if not REPORT_KEY.match(value):
            raise ValueError("report_key 只能是小写字母开头的小写字母/数字/下划线: a-z0-9_")
        return value


class DashboardUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: DashboardConfig
    note: str | None = Field(default=None, max_length=255)


class PublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: int | None = None
    note: str | None = Field(default=None, max_length=255)


class RollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: int
    note: str | None = Field(default=None, max_length=255)


class StatusRequest(BaseModel):
    """改状态：active = 上线（需已有发布版本）；offline = 下线（业务用户隐身，保留线上版本指针）；archived = 删除（软删除，作者/管理员可恢复）。"""

    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "offline", "archived"]
    note: str | None = Field(default=None, max_length=255)


class VisibilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # users 仅保留给历史授权数据读取，界面与新请求不再提供（权限按用户属性判定）
    scope: Literal["all", "roles", "departments", "employee_ids", "names", "users"]
    targets: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_targets(self) -> VisibilityRequest:
        if self.scope != "all" and not self.targets:
            raise ValueError(f"scope={self.scope} 时必须提供 targets")
        return self


class ShareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 分享链接是免登录只读外部链接（给帆软报表目录挂外部链接用），无“真实数据/演示数据”之分
    mode: Literal["link"] = "link"
    expires_in_hours: int = Field(default=24 * 30, ge=1, le=24 * 30)


class DashboardSummary(BaseModel):
    report_key: str
    name: str
    status: str
    owner_id: int | None = None
    owner_name: str | None = None
    visibility_scope: str
    current_version: int | None = None
    updated_at: str | None = None


class VersionItem(BaseModel):
    id: int
    version: int
    note: str | None = None
    created_by: int | None = None
    created_at: str | None = None
    is_current: bool = False


class DashboardDetail(BaseModel):
    report_key: str
    name: str
    status: str
    visibility_scope: str
    visibility: VisibilityRequest
    owner_id: int | None = None
    current_version: VersionItem | None = None
    config: dict | None = None


class ShareResponse(BaseModel):
    token: str
    mode: str
    expires_at: str | None = None


class ShareItem(BaseModel):
    """集中管理用的分享链接条目：带报表名、生成人、生成人数据范围与访问统计。"""

    id: int
    token: str
    report_key: str
    report_name: str
    created_by: int | None = None
    created_by_name: str | None = None
    # 生成人的行级数据范围（org_code）：ALL 表示全量，链接会按全量取数
    creator_scope: str | None = None
    expires_at: str | None = None
    created_at: str | None = None
    # active / expired / offline
    status: str
    visit_count: int = 0
    last_visited_at: str | None = None
