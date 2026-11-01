"""夸克 / UC App 扫码登录（官方 CAS 网页扫码，产出整串 Cookie）。

协议依据：xiaoyaDev/xiaoya-alist ``glue_python/quark_cookie`` 与 ``uc_cookie``；
power721/alist-tvbox ``DriverAccountService``；OpenListTeam/OpenList ``drivers/quark_uc``（__puus 轮换）。
CAS 状态：2000000 成功、50004001 等待、50004002 过期、50004003/50004004 失败/取消。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.native.providers.wire import request_json, require_mapping


@dataclass(frozen=True, slots=True)
class _CasProfile:
    provider_id: str
    label: str
    client_id: str
    cas_base: str
    qr_base: str
    qr_tail: str
    account_info: str
    config_url: str
    product: str
    referer: str
    cookie_domain: str


_OK, _WAITING, _EXPIRED = 2000000, 50004001, 50004002
_FAILED = {50004003: "failed", 50004004: "cancelled"}


class _CasQrLogin:
    method = "qr"
    owned_fields = ("cookie",)
    profile: _CasProfile

    @property
    def provider_id(self) -> str:
        return self.profile.provider_id

    @property
    def label(self) -> str:
        return self.profile.label

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge:
        p = self.profile
        payload = await self._cas(client, "getTokenForQrcodeLogin", {})
        token = str(_members(payload).get("token") or "")
        if payload.get("status") != _OK or not token:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{p.provider_id} QR token is unavailable")
        content = f"{p.qr_base}?token={token}&client_id={p.client_id}{p.qr_tail}"
        return LoginChallenge(qr_content=content, state={"token": token}, ttl_seconds=240)

    async def poll(self, client: httpx.AsyncClient, state: dict[str, Any]) -> LoginPollResult:
        payload = await self._cas(client, "getServiceTicketByQrcodeToken", {"token": state["token"]})
        code = payload.get("status")
        ticket = str(_members(payload).get("service_ticket") or "")
        if code == _OK and ticket:
            return LoginPollResult("authorized", values={"cookie": await self._cookie_for(client, ticket)})
        if code == _EXPIRED:
            return LoginPollResult("expired", message="二维码已过期，请重新获取")
        if code in _FAILED:
            return LoginPollResult(_FAILED[code], message="已在手机上取消登录")  # type: ignore[arg-type]
        return LoginPollResult("pending")

    async def _cas(self, client: httpx.AsyncClient, action: str, extra: dict[str, str]) -> dict[str, Any]:
        params = {"client_id": self.profile.client_id, "v": "1.2", "request_id": str(uuid.uuid4()), **extra}
        return dict(
            require_mapping(await request_json(client, "GET", f"{self.profile.cas_base}/{action}", params=params, provider=self.provider_id), self.provider_id)
        )

    async def _cookie_for(self, client: httpx.AsyncClient, ticket: str) -> str:
        p = self.profile
        # account/info 用 ticket 下发主 Cookie；再请求一次 clouddrive/config 补上 __puus。
        await request_json(client, "GET", p.account_info, params={"st": ticket, "lw": "scan"}, provider=p.provider_id)
        headers = {"Referer": p.referer, "User-Agent": _pc_user_agent(p.provider_id)}
        await request_json(client, "GET", p.config_url, headers=headers, params={"pr": p.product, "fr": "pc", "uc_param_str": ""}, provider=p.provider_id)
        jar = {c.name: c.value for c in client.cookies.jar if c.domain.lstrip(".").endswith(p.cookie_domain) and c.value}
        if "__pus" not in jar:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{p.provider_id} login returned no session cookie")
        return "; ".join(f"{name}={value}" for name, value in jar.items())


def _members(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    members = data.get("members") if isinstance(data, dict) else None
    return members if isinstance(members, dict) else {}


def _pc_user_agent(provider_id: str) -> str:
    # 与 services/netdisk_rapid/quark_share_client.py 的 PC 客户端 UA 保持一致。
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"{provider_id}-cloud-drive/2.5.20 Chrome/100.0.4896.160 Electron/18.3.5.4-b478491100 Safari/537.36 Channel/pckk_other_ch"
    )


class QuarkQrLogin(_CasQrLogin):
    profile = _CasProfile(
        provider_id="quark",
        label="夸克 App 扫码",
        client_id="532",
        cas_base="https://uop.quark.cn/cas/ajax",
        qr_base="https://su.quark.cn/4_eMHBJ",
        qr_tail="&ssb=weblogin&uc_param_str=&uc_biz_str=S%3Acustom%7COPT%3ASAREA%400%7COPT%3AIMMERSIVE%401%7COPT%3ABACK_BTN_STYLE%400",
        account_info="https://pan.quark.cn/account/info",
        config_url="https://drive-pc.quark.cn/1/clouddrive/config",
        product="ucpro",
        referer="https://pan.quark.cn",
        cookie_domain="quark.cn",
    )


class UcQrLogin(_CasQrLogin):
    profile = _CasProfile(
        provider_id="uc",
        label="UC 浏览器 App 扫码",
        client_id="381",
        cas_base="https://api.open.uc.cn/cas/ajax",
        qr_base="https://su.uc.cn/1_n0ZCv",
        qr_tail="&uc_param_str=&uc_biz_str=S%3Acustom%7CC%3Atitlebar_fix",
        account_info="https://drive.uc.cn/account/info",
        config_url="https://pc-api.uc.cn/1/clouddrive/config",
        product="UCBrowser",
        referer="https://drive.uc.cn",
        cookie_domain="uc.cn",
    )


__all__ = ["QuarkQrLogin", "UcQrLogin"]
