"""身份提供者抽象。

外部系统（企微、统一认证等）只回答两件事：你是谁、你在哪个部门。
角色与行级权限永远在平台内判定，不随 IdP 切换而改变。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ExternalIdentity:
    """任意 IdP 归一后的外部身份。"""

    provider: str
    # IdP 内唯一标识：企微为 userid，OIDC 为 sub
    external_id: str
    name: str
    department: str | None = None
    # 供属性/角色映射使用，如 employee_id、wecom_department_id
    attributes: dict[str, str] = field(default_factory=dict)
    raw: dict = field(default_factory=dict)


class SsoProvider(Protocol):
    """跳转式 SSO：前端拿 authorize_url 跳转，回调时用 code 换身份。"""

    code: str
    label: str

    async def authorize_url(self, state: str) -> str: ...

    async def exchange(self, code: str) -> ExternalIdentity: ...
