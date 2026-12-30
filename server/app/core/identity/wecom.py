"""企业微信自建应用：网页授权 / 扫码登录。

只负责把企微 code 换成 ExternalIdentity；落库与授权在 services/identity_provisioning。
"""

from __future__ import annotations

import time
from urllib.parse import quote, urlencode

import httpx

from app.core.config import Settings
from app.core.identity.base import ExternalIdentity

OAUTH_AUTHORIZE_URL = "https://open.weixin.qq.com/connect/oauth2/authorize"
QR_LOGIN_URL = "https://login.work.weixin.qq.com/wwlogin/sso/login"

# 企微对 access_token 获取频率有限制，进程内复用直到过期
_token_cache: dict[str, tuple[str, float]] = {}
_dept_cache: dict[str, tuple[list[dict], float]] = {}


class WeComError(RuntimeError):
    """企微接口或返回内容异常。"""


def _custom_department(profile: dict) -> str | None:
    """从自定义属性（extattr）里取名为 Dept 的文本值。"""
    for attr in (profile.get("extattr") or {}).get("attrs") or []:
        if str(attr.get("name", "")).lower() == "dept":
            text = (attr.get("text") or {}).get("value") or attr.get("value")
            value = str(text or "").strip()
            return value or None
    return None


class WeComProvider:
    code = "wecom"
    label = "企业微信"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def authorize_url(self, state: str) -> str:
        s = self.settings
        redirect = quote(s.wecom_redirect_uri, safe="")
        if s.wecom_login_mode == "qr":
            # urlencode 会自行编码 redirect_uri，不能再传 quote 过的值（会双重编码）
            query = urlencode(
                {
                    "login_type": "CorpApp",
                    "appid": s.wecom_corp_id,
                    "agentid": s.wecom_agent_id,
                    "redirect_uri": s.wecom_redirect_uri,
                    "state": state,
                }
            )
            return f"{QR_LOGIN_URL}?{query}"
        query = (
            f"appid={quote(s.wecom_corp_id)}&redirect_uri={redirect}"
            f"&response_type=code&scope=snsapi_base&state={quote(state)}#wechat_redirect"
        )
        return f"{OAUTH_AUTHORIZE_URL}?{query}"

    async def exchange(self, code: str) -> ExternalIdentity:
        info = await self._get_json("/cgi-bin/auth/getuserinfo", {"code": code}, with_token=True)
        userid = info.get("userid")
        if not userid:
            raise WeComError("企微未返回 userid：可能是外部联系人，或不在应用可见范围")
        profile = await self._get_json("/cgi-bin/user/get", {"userid": userid}, with_token=True)
        identity = await self._identity(str(userid), profile)
        identity.raw = {"userinfo": info, "profile": profile}
        return identity

    async def list_members(self) -> list[ExternalIdentity]:
        """拉应用可见范围内的全部成员（可见范围为全公司时即全员），按 userid 去重。"""
        data = await self._get_json("/cgi-bin/department/list", {}, with_token=True)
        departments = data.get("department") or []
        names = {str(item.get("id")): item.get("name") for item in departments}
        members: dict[str, ExternalIdentity] = {}
        for dept_id in names:
            # 逐个部门取直属成员（fetch_child=0），多部门的成员由去重兜住
            listing = await self._get_json(
                "/cgi-bin/user/list",
                {"department_id": dept_id, "fetch_child": 0},
                with_token=True,
            )
            for profile in listing.get("userlist") or []:
                userid = str(profile.get("userid") or "").strip()
                if not userid or userid in members:
                    continue
                members[userid] = await self._identity(userid, profile, names)
        return list(members.values())

    async def _identity(
        self,
        userid: str,
        profile: dict,
        dept_names: dict[str, str | None] | None = None,
    ) -> ExternalIdentity:
        departments = profile.get("department") or []
        dept_id = str(departments[0]) if departments else ""
        # 组织在自定义属性 Dept 里维护最细一级部门，优先用它；
        # 应用没有通讯录权限时 department 为空、department/list 也返回 0 条
        dept_name = _custom_department(profile)
        if not dept_name and dept_id:
            if dept_names is not None:
                dept_name = dept_names.get(dept_id)
            else:
                dept_name = await self._department_name(dept_id)
        return ExternalIdentity(
            provider=self.code,
            external_id=userid,
            name=profile.get("name") or userid,
            department=dept_name,
            attributes={
                # 企微账号即工号
                "employee_id": userid,
                "email": str(profile.get("email") or profile.get("biz_mail") or ""),
                "wecom_department_id": dept_id,
            },
            raw={"profile": profile},
        )

    async def _department_name(self, dept_id: str) -> str | None:
        for item in await self._departments():
            if str(item.get("id")) == dept_id:
                return item.get("name")
        return None

    async def _departments(self) -> list[dict]:
        corp_id = self.settings.wecom_corp_id
        now = time.time()
        cached = _dept_cache.get(corp_id)
        if cached and cached[1] > now:
            return cached[0]
        data = await self._get_json("/cgi-bin/department/list", {}, with_token=True)
        items = data.get("department") or []
        _dept_cache[corp_id] = (items, now + 300)
        return items

    async def _access_token(self) -> str:
        s = self.settings
        key = f"{s.wecom_corp_id}:{s.wecom_secret}"
        now = time.time()
        cached = _token_cache.get(key)
        if cached and cached[1] > now:
            return cached[0]
        data = await self._get_json(
            "/cgi-bin/gettoken",
            {"corpid": s.wecom_corp_id, "corpsecret": s.wecom_secret},
            with_token=False,
        )
        token = data.get("access_token")
        if not token:
            raise WeComError("企微未返回 access_token")
        _token_cache[key] = (token, now + int(data.get("expires_in", 7200)) - 60)
        return token

    async def _get_json(self, path: str, params: dict, *, with_token: bool) -> dict:
        """所有企微 HTTP 调用的唯一出口，便于单测替换。"""
        query = dict(params)
        if with_token:
            query["access_token"] = await self._access_token()
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(self.settings.wecom_api_base + path, params=query)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise WeComError(f"企微接口不可达：{exc}") from exc
        except ValueError as exc:
            raise WeComError("企微接口返回内容无法解析") from exc
        if data.get("errcode", 0) != 0:
            raise WeComError(f"企微接口出错：{data.get('errmsg')}（{data.get('errcode')}）")
        return data
