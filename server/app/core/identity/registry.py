"""按配置装配可用的登录方式。

AUTH_PROVIDERS 控制启用哪些；企微还需 corp_id / secret / redirect_uri 齐全才对外开放。
"""

from __future__ import annotations

from app.core.config import Settings
from app.core.identity.wecom import WeComProvider

_PASSWORD_PROVIDER = {"code": "local", "label": "账号密码", "kind": "password"}


def _enabled(settings: Settings) -> set[str]:
    return {item.strip() for item in settings.auth_providers.split(",") if item.strip()}


def build_sso_providers(settings: Settings) -> dict[str, WeComProvider]:
    providers: dict[str, WeComProvider] = {}
    if "wecom" not in _enabled(settings):
        return providers
    if settings.wecom_corp_id and settings.wecom_secret and settings.wecom_redirect_uri:
        providers["wecom"] = WeComProvider(settings)
    return providers


def provider_catalog(settings: Settings) -> list[dict[str, str]]:
    """登录页渲染用：只列出当前真正可用的登录方式。"""
    catalog: list[dict[str, str]] = []
    if "local" in _enabled(settings):
        catalog.append(dict(_PASSWORD_PROVIDER))
    for provider in build_sso_providers(settings).values():
        catalog.append({"code": provider.code, "label": provider.label, "kind": "redirect"})
    return catalog


def local_login_enabled(settings: Settings) -> bool:
    return "local" in _enabled(settings)
