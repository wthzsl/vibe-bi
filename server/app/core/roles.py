"""角色层级：管理 > 开发 > 查看。

一人只挂一个角色；高级角色包含低级的全部能力，鉴权处按需显式列出
（如 require_roles("developer", "admin")）。priority 越小权限越高。
"""

from __future__ import annotations

ALL_ROLES: tuple[str, ...] = ("admin", "developer", "viewer")
ROLE_PRIORITY: dict[str, int] = {code: index for index, code in enumerate(ALL_ROLES)}
