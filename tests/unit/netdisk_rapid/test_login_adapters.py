from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.adapters import default_login_adapters
from services.netdisk_rapid.login.aliyun import AliyunQrLogin
from services.netdisk_rapid.login.baidu import BaiduQrLogin
from services.netdisk_rapid.login.cloud189 import Cloud189QrLogin
from services.netdisk_rapid.login.guangya import GuangyaQrLogin
from services.netdisk_rapid.login.pan123 import Pan123QrLogin
from services.netdisk_rapid.login.quark_uc import QuarkQrLogin, UcQrLogin
from services.netdisk_rapid.login.service import SourceLoginService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _json(payload: object, status: int = 200, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(payload).encode(), headers={"content-type": "application/json", **(headers or {})})


async def test_pan123_qr_generate_poll_and_token() -> None:
    # 协议依据：ChenyangGao/p123client login_qrcode_*；OpenList drivers/123（Bearer token）
    seen: list[httpx.Request] = []
    results = iter(
        [
            _json({"code": 0, "data": {"loginStatus": 0}}),
            _json({"code": 0, "data": {"loginStatus": 1}}),
            _json({"code": 200, "data": {"token": "synthetic-web-token"}}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/user/qr-code/generate":
            return _json({"code": 0, "data": {"uniID": "uni-1", "url": "https://www.123pan.com/wx-app-login.html"}})
        if request.url.path == "/api/user/qr-code/result":
            assert parse_qs(urlsplit(str(request.url)).query) == {"uniID": ["uni-1"]}
            return next(results)
        raise AssertionError(request.url)

    adapter = Pan123QrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert challenge.qr_content == "https://www.123pan.com/wx-app-login.html?env=production&uniID=uni-1&source=123pan&type=login"
        assert (await adapter.poll(client, challenge.state)).status == "pending"
        assert (await adapter.poll(client, challenge.state)).status == "scanned"
        done = await adapter.poll(client, challenge.state)
    assert done.status == "authorized"
    assert done.values == {"access_token": "synthetic-web-token", "auth_protocol": "pan123_web"}
    assert all(r.url.host == "login.123pan.com" for r in seen)
    assert seen[0].headers["platform"] == "web"


@pytest.mark.parametrize(("login_status", "expected"), [(2, "cancelled"), (4, "expired"), (3, "scanned")])
async def test_pan123_terminal_and_confirming_states(login_status: int, expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json({"code": 0, "data": {"loginStatus": login_status}})

    async with _client(handler) as client:
        assert (await Pan123QrLogin().poll(client, {"uni_id": "uni-1"})).status == expected


def _aliyun_biz_ext(refresh: str) -> str:
    import base64

    raw = json.dumps({"pds_login_result": {"refreshToken": refresh, "userId": "u-qr", "nickName": "测试"}}, ensure_ascii=False)
    return base64.b64encode(raw.encode("gb18030")).decode("ascii")


async def test_aliyun_qr_confirm_exchanges_rotated_token_and_resource_drive() -> None:
    # 协议依据：foyoux/aligo core/Auth.py；pancras-loe/115-station internal/api/aliyun.go
    statuses = iter(["NEW", "SCANED", "CONFIRMED"])
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/generate.do"):
            return _json({"content": {"data": {"codeContent": "https://passport.example/qr/abc", "ck": "ck-1", "t": 1700}}})
        if path.endswith("/query.do"):
            assert parse_qs(request.content.decode()) == {"t": ["1700"], "ck": ["ck-1"]}
            status = next(statuses)
            data = {"qrCodeStatus": status}
            if status == "CONFIRMED":
                data["bizExt"] = _aliyun_biz_ext("qr-refresh")
            return _json({"content": {"data": data}})
        if path == "/v2/account/token":
            assert json.loads(request.content) == {"grant_type": "refresh_token", "refresh_token": "qr-refresh"}
            return _json({"access_token": "acc-1", "refresh_token": "rotated-refresh", "user_id": "u-1", "default_drive_id": "backup-drive"})
        if path == "/v2/user/get":
            assert request.headers["authorization"] == "Bearer acc-1"
            return _json({"user_id": "u-1", "resource_drive_id": "resource-drive", "default_drive_id": "backup-drive"})
        raise AssertionError(str(request.url))

    adapter = AliyunQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert challenge.qr_content == "https://passport.example/qr/abc"
        assert (await adapter.poll(client, challenge.state)).status == "pending"
        assert (await adapter.poll(client, challenge.state)).status == "scanned"
        done = await adapter.poll(client, challenge.state)
    assert done.status == "authorized"
    assert done.values == {"refresh_token": "rotated-refresh", "access_token": "acc-1", "user_id": "u-1", "drive_id": "resource-drive"}
    assert {r.url.host for r in seen} == {"passport.aliyundrive.com", "auth.alipan.com", "api.alipan.com"}


@pytest.mark.parametrize(("status", "expected"), [("EXPIRED", "expired"), ("CANCELED", "cancelled")])
async def test_aliyun_terminal_states(status: str, expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json({"content": {"data": {"qrCodeStatus": status}}})

    async with _client(handler) as client:
        assert (await AliyunQrLogin().poll(client, {"t": "1", "ck": "c"})).status == expected


def _cas_handler(*, cas_host: str, account_host: str, config_host: str, domain: str, statuses: list[int], seen: list[httpx.Request]):
    codes = iter(statuses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        host, path = request.url.host, request.url.path
        if host == cas_host and path.endswith("/getTokenForQrcodeLogin"):
            return _json({"status": 2000000, "data": {"members": {"token": "qr-token"}}})
        if host == cas_host and path.endswith("/getServiceTicketByQrcodeToken"):
            assert request.url.params["token"] == "qr-token"
            code = next(codes)
            members = {"service_ticket": "st-1"} if code == 2000000 else {}
            return _json({"status": code, "data": {"members": members}})
        if host == account_host and path == "/account/info":
            assert request.url.params["st"] == "st-1"
            cookies = [("set-cookie", f"{name}=v-{name}; Domain=.{domain}; Path=/") for name in ("__pus", "__kps", "__uid")]
            return httpx.Response(200, headers=[("content-type", "application/json"), *cookies], content=b'{"success":true,"data":{"nickname":"n"}}')
        if host == config_host and path == "/1/clouddrive/config":
            assert "__pus=v-__pus" in request.headers["cookie"]
            return httpx.Response(
                200, headers=[("content-type", "application/json"), ("set-cookie", f"__puus=v-__puus; Domain=.{domain}; Path=/")], content=b'{"status":200}'
            )
        raise AssertionError(str(request.url))

    return handler


async def test_quark_cas_qr_collects_full_cookie() -> None:
    # 协议依据：xiaoyaDev/xiaoya-alist glue_python/quark_cookie；power721/alist-tvbox DriverAccountService
    seen: list[httpx.Request] = []
    handler = _cas_handler(
        cas_host="uop.quark.cn", account_host="pan.quark.cn", config_host="drive-pc.quark.cn", domain="quark.cn", statuses=[50004001, 2000000], seen=seen
    )
    adapter = QuarkQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert challenge.qr_content.startswith("https://su.quark.cn/4_eMHBJ?token=qr-token&client_id=532&ssb=weblogin")
        assert (await adapter.poll(client, challenge.state)).status == "pending"
        done = await adapter.poll(client, challenge.state)
    assert done.status == "authorized"
    cookie = dict(part.split("=", 1) for part in done.values["cookie"].split("; "))
    assert cookie == {"__pus": "v-__pus", "__kps": "v-__kps", "__uid": "v-__uid", "__puus": "v-__puus"}
    assert set(done.values) == {"cookie"}
    assert seen[0].url.params["client_id"] == "532"


async def test_uc_cas_qr_uses_uc_endpoints_and_expiry() -> None:
    seen: list[httpx.Request] = []
    handler = _cas_handler(cas_host="api.open.uc.cn", account_host="drive.uc.cn", config_host="pc-api.uc.cn", domain="uc.cn", statuses=[50004002], seen=seen)
    adapter = UcQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert challenge.qr_content.startswith("https://su.uc.cn/1_n0ZCv?token=qr-token&client_id=381")
        expired = await adapter.poll(client, challenge.state)
    assert expired.status == "expired"
    assert seen[0].url.params["client_id"] == "381"


async def test_cas_confirmed_without_session_cookie_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getServiceTicketByQrcodeToken"):
            return _json({"status": 2000000, "data": {"members": {"service_ticket": "st-1"}}})
        return _json({"status": 200})

    async with _client(handler) as client:
        with pytest.raises(Exception) as error:
            await QuarkQrLogin().poll(client, {"token": "qr-token"})
    assert getattr(error.value, "code", "") == "NATIVE_PROVIDER_RESPONSE_INVALID"


def _guangya_token_error(error: str) -> httpx.Response:
    return _json({"error": error, "error_code": 4050, "error_description": "synthetic"}, status=400)


async def test_guangya_device_code_flow_binds_one_device_and_saves_tokens() -> None:
    # 协议依据：RFC 8628 设备码授权；光鸭账号中心 account.guangyapan.com 的 device/code 与 token 端点（已匿名实测取码 + pending）
    seen: list[httpx.Request] = []
    polls = iter(
        [
            _guangya_token_error("authorization_pending"),
            _guangya_token_error("slow_down"),
            _json({"access_token": "synthetic-access", "refresh_token": "synthetic-refresh", "expires_in": 7200, "sub": "user-42"}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        assert body["client_id"] == "aMe-8VSlkrbQXpUR"
        if request.url.path == "/v1/auth/device/code":
            assert body["scope"] == "user"
            return _json(
                {
                    "device_code": "synthetic-device-code",
                    "user_code": "ABCD-EFGH",
                    "expires_in": 120,
                    "interval": 2,
                    "verification_uri_complete": "https://account.guangyapan.com/__/auth/device/?client_id=aMe-8VSlkrbQXpUR&user_code=ABCD-EFGH",
                }
            )
        if request.url.path == "/v1/auth/token":
            assert body == {
                "client_id": "aMe-8VSlkrbQXpUR",
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": "synthetic-device-code",
            }
            return next(polls)
        raise AssertionError(request.url)

    adapter = GuangyaQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert challenge.qr_content == "https://account.guangyapan.com/__/auth/device/?client_id=aMe-8VSlkrbQXpUR&user_code=ABCD-EFGH"
        assert challenge.ttl_seconds == 120
        assert (await adapter.poll(client, challenge.state)).status == "pending"
        assert (await adapter.poll(client, challenge.state)).status == "pending"
        done = await adapter.poll(client, challenge.state)
    assert done.status == "authorized"
    device_ids = {r.headers["X-Device-Id"] for r in seen}
    assert len(device_ids) == 1
    device_id = device_ids.pop()
    assert len(device_id) == 32
    assert done.values == {
        "access_token": "synthetic-access",
        "refresh_token": "synthetic-refresh",
        "client_id": "aMe-8VSlkrbQXpUR",
        "device_id": device_id,
        "user_id": "user-42",
    }
    assert all(r.url.host == "account.guangyapan.com" for r in seen)
    assert all(r.headers["X-Device-Sign"] == f"wdi10.{device_id}" for r in seen)


@pytest.mark.parametrize(
    ("error", "expected"),
    [("access_denied", "cancelled"), ("expired_token", "expired"), ("invalid_grant", "expired"), ("invalid_client", "failed")],
)
async def test_guangya_device_code_terminal_errors(error: str, expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/auth/device/code":
            return _json({"device_code": "dc", "verification_uri_complete": "https://account.guangyapan.com/__/auth/device/?user_code=X", "expires_in": 120})
        return _guangya_token_error(error)

    adapter = GuangyaQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        result = await adapter.poll(client, challenge.state)
    assert result.status == expected
    assert result.message
    assert "synthetic" not in (result.message or "")


async def test_guangya_device_code_rejects_incomplete_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/auth/device/code":
            return _json({"device_code": "dc", "expires_in": 120})
        raise AssertionError(request.url)

    async with _client(handler) as client:
        with pytest.raises(NetdiskRapidError) as error:
            await GuangyaQrLogin().start(client)
    assert error.value.code == "NATIVE_PROVIDER_RESPONSE_INVALID"


_PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-qr"


def _baidu_qr_routes(request: httpx.Request) -> httpx.Response | None:
    if request.url.path == "/v2/api/getqrcode":
        return _json({"errno": 0, "imgurl": "passport.baidu.com/v2/api/qrcode?sign=s1&lp=pc", "sign": "s1", "prompt": ""})
    if request.url.path == "/v2/api/qrcode":
        # 图片地址自带的 sign 查询串必须原样带上（httpx 传空 params 会把它清掉）。
        assert parse_qs(urlsplit(str(request.url)).query) == {"sign": ["s1"], "lp": ["pc"]}
        return httpx.Response(200, content=_PNG, headers={"content-type": "image/png"})
    return None


def _channel(event: dict | None) -> httpx.Response:
    return _json({"errno": 1} if event is None else {"errno": 0, "channel_v": json.dumps(event)})


async def test_baidu_passport_qr_long_poll_exchange_and_pan_scoped_stoken() -> None:
    # 协议依据：百度通行证网页扫码（getqrcode / channel/unicast 长轮询 / qrbdusslogin），已匿名实测取码与 30 秒无事件返回 errno=1
    seen: list[httpx.Request] = []
    events = iter([None, {"status": 1}, None, {"status": 0, "v": "temp-bduss"}])

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        qr = _baidu_qr_routes(request)
        if qr is not None:
            return qr
        path, query = request.url.path, parse_qs(urlsplit(str(request.url)).query)
        if path == "/channel/unicast":
            assert query["channel_id"] == ["s1"]
            event = next(events)
            if event == "timeout":
                raise httpx.ReadTimeout("long poll ended", request=request)
            return _channel(event)
        if path == "/v3/login/main/qrbdusslogin":
            assert query["bduss"] == ["temp-bduss"]
            return httpx.Response(
                200,
                text="{'errInfo':{'no': '0'}}",
                headers=[("set-cookie", "BDUSS=real-bduss; Domain=.baidu.com; Path=/"), ("set-cookie", "STOKEN=passport-only; Path=/")],
            )
        if path == "/api/loginStatus":
            # 保存前用转存同款接口确认网盘认这份 Cookie（能拿到 bdstoken）。
            assert dict(part.split("=", 1) for part in request.headers["cookie"].split("; ")) == {"BDUSS": "real-bduss", "STOKEN": "pan-stoken"}
            return _json({"errno": 0, "login_info": {"bdstoken": "csrf", "uk": 1}})
        if request.url.host == "pan.baidu.com" and "from" not in query:
            return httpx.Response(302, headers={"location": "https://passport.baidu.com/v3/login/api/auth/?return_type=5&tpl=netdisk"})
        if path == "/v3/login/api/auth/":
            return httpx.Response(302, headers={"location": "https://pan.baidu.com/disk/home?from=auth"})
        if request.url.host == "pan.baidu.com":
            return httpx.Response(200, text="ok", headers={"set-cookie": "STOKEN=pan-stoken; Domain=pan.baidu.com; Path=/"})
        raise AssertionError(request.url)

    adapter = BaiduQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert challenge.qr_png == _PNG and challenge.qr_content is None
        statuses = [(await adapter.poll(client, challenge.state)).status for _ in range(3)]
        done = await adapter.poll(client, challenge.state)
    assert statuses == ["pending", "scanned", "scanned"]
    assert done.status == "authorized"
    assert set(done.values) == {"cookie"}
    pairs = dict(part.split("=", 1) for part in done.values["cookie"].split("; "))
    assert pairs == {"BDUSS": "real-bduss", "STOKEN": "pan-stoken"}
    assert {r.url.host for r in seen} == {"passport.baidu.com", "pan.baidu.com"}


async def test_baidu_cookie_rejected_by_netdisk_is_not_saved() -> None:
    # Cookie 名都在不代表网盘认：loginStatus 拿不到 bdstoken 时转存一定失败，扫码阶段就要明确失败。
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v3/login/main/qrbdusslogin":
            return httpx.Response(200, text="{}", headers={"set-cookie": "BDUSS=real; Domain=.baidu.com; Path=/"})
        if request.url.path == "/api/loginStatus":
            return _json({"errno": 0, "login_info": {"uk": 0}})
        if request.url.host == "pan.baidu.com":
            return httpx.Response(200, text="ok", headers={"set-cookie": "STOKEN=pan; Domain=pan.baidu.com; Path=/"})
        raise AssertionError(request.url)

    async with _client(handler) as client:
        result = await BaiduQrLogin().poll(client, {"sign": "s1", "gid": "g1", "bduss": "temp-bduss"})
    assert result.status == "failed"
    assert "手动" in (result.message or "")
    assert not result.values


async def test_baidu_long_poll_timeout_is_waiting_and_cancel_is_terminal() -> None:
    events = iter(["timeout", {"status": 2}])

    def handler(request: httpx.Request) -> httpx.Response:
        qr = _baidu_qr_routes(request)
        if qr is not None:
            return qr
        event = next(events)
        if event == "timeout":
            raise httpx.ReadTimeout("long poll ended", request=request)
        return _channel(event)

    adapter = BaiduQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert (await adapter.poll(client, challenge.state)).status == "pending"
        cancelled = await adapter.poll(client, challenge.state)
    assert cancelled.status == "cancelled"
    assert cancelled.message


async def test_baidu_confirm_is_consumed_once_and_missing_stoken_fails_without_leaving_baidu() -> None:
    seen: list[httpx.Request] = []
    logins = iter([httpx.Response(502), httpx.Response(200, text="{}", headers={"set-cookie": "BDUSS=real; Domain=.baidu.com; Path=/"})])

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        qr = _baidu_qr_routes(request)
        if qr is not None:
            return qr
        if request.url.path == "/channel/unicast":
            return _channel({"status": 0, "v": "temp-bduss"})
        if request.url.path == "/v3/login/main/qrbdusslogin":
            return next(logins)
        if request.url.host == "pan.baidu.com":
            return httpx.Response(302, headers={"location": "https://evil.example.com/steal"})
        if request.url.path == "/v3/login/api/auth/":
            return httpx.Response(200, text="no redirect")
        raise AssertionError(request.url)

    adapter = BaiduQrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        with pytest.raises(NetdiskRapidError):
            await adapter.poll(client, challenge.state)
        result = await adapter.poll(client, challenge.state)
    assert result.status == "failed"
    assert "手动" in (result.message or "")
    assert sum(r.url.path == "/channel/unicast" for r in seen) == 1
    assert all(r.url.host != "evil.example.com" for r in seen)


async def test_baidu_qr_image_must_come_from_passport_and_be_png() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json({"errno": 0, "imgurl": "evil.example.com/qr.png", "sign": "s1"})

    async with _client(handler) as client:
        with pytest.raises(NetdiskRapidError) as error:
            await BaiduQrLogin().start(client)
    assert error.value.code == "NATIVE_PROVIDER_RESPONSE_INVALID"


_UUID_URL = "https://open.e.189.cn/api/account/qrClient?uuid=U1"
_PC_REDIRECT = "https://m.cloud.189.cn/zhuanti/2020/loginErrorPc/index.html?token=synthetic"


def _cloud189_routes(states: list[dict], *, session: httpx.Response | None = None, sso: httpx.Response | None = None, seen: list | None = None):
    remaining = iter(states)

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        path = request.url.path
        form = parse_qs(request.content.decode()) if request.method == "POST" else {}
        if path == "/api/portal/unifyLoginForPC.action":
            return httpx.Response(302, headers={"location": "https://open.e.189.cn/api/logbox/oauth2/unifyAccountLogin.do?appId=9317140619"})
        if path == "/api/logbox/oauth2/unifyAccountLogin.do":
            return httpx.Response(302, headers={"location": "/api/logbox/separate/web/index.html?appId=9317140619&lt=LT1&reqId=REQ1&encryptUrl=x"})
        if path == "/api/logbox/separate/web/index.html":
            return httpx.Response(200, text="<html></html>")
        if path.startswith("/api/logbox/oauth2/"):
            assert (request.headers["lt"], request.headers["reqId"]) == ("LT1", "REQ1")
        if path == "/api/logbox/oauth2/appConf.do":
            assert form["appKey"] == ["9317140619"]
            return _json({"result": "0", "data": {"paramId": "P1", "returnUrl": "https://m.cloud.189.cn/zhuanti/2020/loginErrorPc/index.html"}})
        if path == "/api/logbox/oauth2/getUUID.do":
            return _json({"result": 0, "uuid": _UUID_URL, "encryuuid": "E1"})
        if path == "/api/logbox/oauth2/qrcodeLoginState.do":
            assert (form["uuid"], form["encryuuid"], form["paramId"]) == ([_UUID_URL], ["E1"], ["P1"])
            return _json(next(remaining))
        if path == "/getSessionForPC.action":
            assert parse_qs(urlsplit(str(request.url)).query)["redirectURL"] == [_PC_REDIRECT]
            assert request.headers["accept"].startswith("application/json")
            return session or _json({"res_code": 0, "sessionKey": "SK", "sessionSecret": "SS"})
        if path == "/api/portal/ssoLogin.action":
            assert parse_qs(urlsplit(str(request.url)).query)["sessionKey"] == ["SK"]
            return sso or httpx.Response(
                302,
                headers={"location": "https://cloud.189.cn/main.action", "set-cookie": "COOKIE_LOGIN_USER=WEBCOOKIE; Domain=cloud.189.cn; Path=/; HttpOnly"},
            )
        raise AssertionError(request.url)

    return handler


async def test_cloud189_pc_qr_login_saves_web_cookie_and_signed_session() -> None:
    # 协议依据：天翼账号 PC 统一登录（unifyLoginForPC → logbox appConf/getUUID/qrcodeLoginState），已匿名实测取码与 -106；
    # getSessionForPC 换会话、ssoLogin 换网页 Cookie（无效 sessionKey 时返回 400 与 Max-Age=0 的清除 Cookie，已匿名实测）。
    seen: list[httpx.Request] = []
    handler = _cloud189_routes([{"status": -106}, {"status": -11002}, {"status": 0, "redirectUrl": _PC_REDIRECT}], seen=seen)
    adapter = Cloud189QrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        assert challenge.qr_content == _UUID_URL
        assert "LT1" not in repr(challenge.qr_content)
        statuses = [(await adapter.poll(client, challenge.state)).status for _ in range(2)]
        done = await adapter.poll(client, challenge.state)
    assert statuses == ["pending", "scanned"]
    assert done.status == "authorized"
    assert done.values == {"cookie": "COOKIE_LOGIN_USER=WEBCOOKIE", "session_key": "SK", "session_secret": "SS"}
    assert all(r.url.host.endswith("189.cn") for r in seen)


async def test_cloud189_expired_qr_is_terminal() -> None:
    adapter = Cloud189QrLogin()
    async with _client(_cloud189_routes([{"status": -11001}])) as client:
        challenge = await adapter.start(client)
        result = await adapter.poll(client, challenge.state)
    assert result.status == "expired"
    assert result.message


@pytest.mark.parametrize(
    "broken",
    [
        {"session": _json({"res_code": "AnalysisRedirectURLAbnormal", "res_message": "synthetic"}, status=400)},
        {
            "sso": httpx.Response(
                400, json={"errorCode": "InvalidSessionKey"}, headers={"set-cookie": "COOKIE_LOGIN_USER=; Max-Age=0; Domain=cloud.189.cn; Path=/"}
            )
        },
    ],
)
async def test_cloud189_exchange_rejections_fail_without_saving(broken: dict) -> None:
    adapter = Cloud189QrLogin()
    async with _client(_cloud189_routes([{"status": 0, "redirectUrl": _PC_REDIRECT}], **broken)) as client:
        challenge = await adapter.start(client)
        result = await adapter.poll(client, challenge.state)
    assert result.status == "failed"
    assert result.values == {}
    assert "synthetic" not in (result.message or "")


async def test_cloud189_transient_session_error_retries_exchange_only() -> None:
    seen: list[httpx.Request] = []
    sessions = iter([httpx.Response(502), _json({"res_code": 0, "sessionKey": "SK", "sessionSecret": "SS"})])
    base = _cloud189_routes([{"status": 0, "redirectUrl": _PC_REDIRECT}], seen=seen)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/getSessionForPC.action":
            seen.append(request)
            return next(sessions)
        return base(request)

    adapter = Cloud189QrLogin()
    async with _client(handler) as client:
        challenge = await adapter.start(client)
        with pytest.raises(NetdiskRapidError):
            await adapter.poll(client, challenge.state)
        done = await adapter.poll(client, challenge.state)
    assert done.status == "authorized"
    assert sum(r.url.path == "/api/logbox/oauth2/qrcodeLoginState.do" for r in seen) == 1


async def test_runtime_registers_scan_login_for_every_source_it_can_fully_authorize() -> None:
    # 迅雷 / PikPak 的分享读取要设备绑定的验证签名（error_code 9），扫码令牌补不上这份材料，因此只提供手动填写。
    adapters = default_login_adapters()
    assert {a.provider_id for a in adapters} == {"quark", "uc", "pan123", "aliyun", "guangya", "baidu", "cloud189"}
    assert all(a.method == "qr" and a.label.endswith("扫码") for a in adapters)
    SourceLoginService(RapidCredentialStore(AsyncInMemoryNetdiskRapidStore()), adapters=adapters)
