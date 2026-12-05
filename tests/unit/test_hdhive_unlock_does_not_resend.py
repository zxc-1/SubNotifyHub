"""HDHive 付费解锁：请求可能已经到了 HDHive 时，不换接口重发（免得重复扣积分）。

一次「确认解锁」以前会按 签名接口 → 资源页接口 → 旧接口 依次重发解锁请求：前一个超时、返回 5xx 或格式不认识就换下一个，
资源页接口返回空结果时还会自己再发两次。现在只有确定这次没解锁（请求没发出去，或 HDHive 明确拒绝）才换接口；
说不准时改用不扣分的接口查链接，查不到就报「结果不确定」。
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from tg_bot.features.hdhive import client, service
from tg_bot.features.hdhive.errors import HDHiveActionResultUnclear, HDHiveUnlockUncertain

LINK = {"full_url": "https://115cdn.com/s/swdemo?password=ab12"}
CONTEXT = SimpleNamespace(cookies={"token": "session"}, bind_token="bind", user_id="42")
_REQ = httpx.Request("POST", "https://hdhive.com/api/customer/resources/demo/unlock")
UNLOCK_ROUTES = ("signed_unlock", "page_unlock", "go_unlock")


class _Response:
    def __init__(self, status: int, payload: Any = None, *, text: str = "") -> None:
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("返回的不是 JSON")
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(str(self.status_code), request=_REQ, response=httpx.Response(self.status_code, request=_REQ))


def _status_error(status: int) -> httpx.HTTPStatusError:
    return httpx.HTTPStatusError(str(status), request=_REQ, response=httpx.Response(status, request=_REQ, text="denied"))


class _HDHive:
    """记下每个接口被调了几次；结果由用例指定，是异常就抛出来。"""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.signed_url: Any = _Response(200, {"success": False, "message": "请先解锁"})
        self.signed_unlock: Any = _Response(200, {"success": True, "data": dict(LINK)})
        self.page_unlock: Any = {"response": {"success": True, "data": dict(LINK)}}
        self.go_unlock: Any = _Response(200, {"success": True, "data": "cipher"})
        self.free_link: Any = dict(LINK)

    def unlock_requests(self) -> list[str]:
        return [name for name in self.calls if name in UNLOCK_ROUTES]

    def answer(self, name: str) -> Any:
        self.calls.append(name)
        value = getattr(self, name)
        if isinstance(value, BaseException):
            raise value
        return value


def _install(monkeypatch: pytest.MonkeyPatch, hd: _HDHive, *, signed: bool = True) -> None:
    monkeypatch.setattr(service, "get_signed_auth_context", lambda: CONTEXT if signed else None)
    monkeypatch.setattr(service, "_encrypt_with_fallback", lambda *_args, **_kwargs: ("cipher", "/resource/demo"))
    monkeypatch.setattr(service, "decrypt_data", lambda *_args, **_kwargs: dict(LINK))
    monkeypatch.setattr(service, "_iter_referer_paths", lambda _slug, _pan_type: ["/resource/demo"])

    def _signed_request(*, context: Any, operation: str, slug: str, encrypted_value: str) -> Any:
        return hd.answer("signed_url" if operation == "url" else "signed_unlock")

    class _GoClient:
        def post(self, _url: str, **_kwargs: Any) -> Any:
            return hd.answer("go_unlock")

    @contextmanager
    def _go_session():
        yield _GoClient()

    monkeypatch.setattr(service, "_signed_resource_request", _signed_request)
    monkeypatch.setattr(service, "unlock_resource_v2", lambda *, slug, referer_path: hd.answer("page_unlock"))
    monkeypatch.setattr(client, "_get_session_or_raise", _go_session)
    monkeypatch.setattr(service, "get_resource_url", lambda _slug, _pan_type: hd.answer("free_link"))


def test_link_found_before_unlocking_sends_no_unlock_request(monkeypatch: pytest.MonkeyPatch) -> None:
    # 上次结果说不准、或者在网页上解锁过：先用不扣分的接口查到链接，就不再发解锁请求
    hd = _HDHive()
    hd.signed_url = _Response(200, {"success": True, "data": dict(LINK)})
    _install(monkeypatch, hd)

    assert service.unlock_resource("demo", "115") == LINK
    assert hd.unlock_requests() == []


UNCLEAR_SIGNED = {
    "读超时": httpx.ReadTimeout("读超时", request=_REQ),
    "对方断开": httpx.RemoteProtocolError("对方断开", request=_REQ),
    "写超时": httpx.WriteTimeout("写超时", request=_REQ),
    "502 网页": _Response(502, None, text="<html>Bad Gateway</html>"),
    "500 业务失败": _Response(500, {"success": False, "message": "内部错误"}),
    "200 网页": _Response(200, None, text="<html>维护中</html>"),
    "200 没有 success": _Response(200, {"code": 200, "data": {}}),
}


@pytest.mark.parametrize("unclear", list(UNCLEAR_SIGNED.values()), ids=list(UNCLEAR_SIGNED))
def test_signed_unlock_with_unclear_result_is_not_resent(monkeypatch: pytest.MonkeyPatch, unclear: Any) -> None:
    hd = _HDHive()
    hd.signed_unlock = unclear
    _install(monkeypatch, hd)

    assert service.unlock_resource("demo", "115") == LINK
    assert hd.unlock_requests() == ["signed_unlock"]
    assert hd.calls[-1] == "free_link"


def test_unclear_unlock_without_link_reports_uncertain(monkeypatch: pytest.MonkeyPatch) -> None:
    hd = _HDHive()
    hd.signed_unlock = httpx.ReadTimeout("读超时", request=_REQ)
    hd.free_link = {"success": False, "message": "请先解锁"}
    _install(monkeypatch, hd)

    with pytest.raises(HDHiveUnlockUncertain) as info:
        service.unlock_resource("demo", "115")

    assert info.value.retry_checks_first is True
    assert hd.unlock_requests() == ["signed_unlock"]


def test_unclear_unlock_reports_uncertain_when_checking_the_link_fails_too(monkeypatch: pytest.MonkeyPatch) -> None:
    hd = _HDHive()
    hd.signed_unlock = _Response(502, None, text="Bad Gateway")
    hd.free_link = httpx.ConnectTimeout("连不上", request=_REQ)
    _install(monkeypatch, hd)

    with pytest.raises(HDHiveUnlockUncertain):
        service.unlock_resource("demo", "115")

    assert hd.unlock_requests() == ["signed_unlock"]


SURELY_NOT_UNLOCKED = {
    "连不上": httpx.ConnectError("连不上", request=_REQ),
    "连接超时": httpx.ConnectTimeout("连接超时", request=_REQ),
    "握手失败": service._SignedRequestNotSent("握手失败"),
    "403 网页": _Response(403, None, text="Forbidden"),
    "404": _Response(404, {"success": False, "message": "not found"}),
    "429 网页": _Response(429, None, text="Too Many Requests"),
    "明确失败": _Response(200, {"success": False, "message": "积分不足"}),
}


@pytest.mark.parametrize("refused", list(SURELY_NOT_UNLOCKED.values()), ids=list(SURELY_NOT_UNLOCKED))
def test_signed_unlock_that_surely_did_not_unlock_falls_back(monkeypatch: pytest.MonkeyPatch, refused: Any) -> None:
    hd = _HDHive()
    hd.signed_unlock = refused
    _install(monkeypatch, hd)

    assert service.unlock_resource("demo", "115") == LINK
    assert hd.unlock_requests() == ["signed_unlock", "page_unlock"]


def test_encrypt_failure_before_signed_unlock_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    # 加密参数是单独的请求：它失败时解锁请求还没发出
    hd = _HDHive()
    _install(monkeypatch, hd)

    def _encrypt_fails(*_args: Any, **_kwargs: Any) -> tuple[str, str]:
        raise httpx.ReadTimeout("加密动作超时", request=_REQ)

    monkeypatch.setattr(service, "_encrypt_with_fallback", _encrypt_fails)

    assert service.unlock_resource("demo", "115") == LINK
    assert hd.unlock_requests() == ["page_unlock"]


def test_unlocked_but_undecryptable_signed_data_is_not_unlocked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    hd = _HDHive()
    hd.signed_unlock = _Response(200, {"success": True, "data": "legacy-cipher"})
    _install(monkeypatch, hd)

    def _decrypt_fails(*_args: Any, **_kwargs: Any) -> dict:
        raise ValueError("解密动作已更新")

    monkeypatch.setattr(service, "decrypt_data", _decrypt_fails)

    result = service.unlock_resource("demo", "115")

    # 解锁已经成功：交给调用方用不扣分的接口取链接
    assert result.get("success") is True and not result.get("full_url") and not result.get("url")
    assert hd.unlock_requests() == ["signed_unlock"]


UNCLEAR_PAGE = {
    "发出后出错": HDHiveActionResultUnclear("读超时"),
    "不认识的返回": {"raw": "<html>"},
    "没有 success": {"response": {"code": 200}},
}


@pytest.mark.parametrize("unclear", list(UNCLEAR_PAGE.values()), ids=list(UNCLEAR_PAGE))
def test_page_unlock_with_unclear_result_does_not_fall_back_to_go_api(monkeypatch: pytest.MonkeyPatch, unclear: Any) -> None:
    hd = _HDHive()
    hd.signed_unlock = _Response(200, {"success": False, "message": "签名已过期"})
    hd.page_unlock = unclear
    _install(monkeypatch, hd)

    assert service.unlock_resource("demo", "115") == LINK
    assert hd.unlock_requests() == ["signed_unlock", "page_unlock"]
    assert hd.calls[-1] == "free_link"


PAGE_SURELY_NOT_UNLOCKED = {
    "明确失败": {"response": {"success": False, "message": "积分不足"}},
    "没有动作 ID": RuntimeError("未获得资源解锁动作ID"),
    "403": _status_error(403),
    "连不上": httpx.ConnectError("连不上", request=_REQ),
}


@pytest.mark.parametrize("refused", list(PAGE_SURELY_NOT_UNLOCKED.values()), ids=list(PAGE_SURELY_NOT_UNLOCKED))
def test_page_unlock_that_surely_did_not_unlock_falls_back_to_go_api(monkeypatch: pytest.MonkeyPatch, refused: Any) -> None:
    hd = _HDHive()
    hd.signed_unlock = _Response(200, {"success": False})
    hd.page_unlock = refused
    _install(monkeypatch, hd)

    assert service.unlock_resource("demo", "115") == LINK
    assert hd.unlock_requests() == ["signed_unlock", "page_unlock", "go_unlock"]


UNCLEAR_GO = {
    "读超时": httpx.ReadTimeout("读超时", request=_REQ),
    "503": _Response(503, None, text="busy"),
    "200 网页": _Response(200, None, text="<html>"),
    "200 没有 success": _Response(200, {"code": 0}),
}


@pytest.mark.parametrize("unclear", list(UNCLEAR_GO.values()), ids=list(UNCLEAR_GO))
def test_go_api_unlock_with_unclear_result_checks_the_link(monkeypatch: pytest.MonkeyPatch, unclear: Any) -> None:
    hd = _HDHive()
    hd.signed_unlock = _Response(200, {"success": False})
    hd.page_unlock = {"response": {"success": False}}
    hd.go_unlock = unclear
    hd.free_link = {}
    _install(monkeypatch, hd)

    with pytest.raises(HDHiveUnlockUncertain):
        service.unlock_resource("demo", "115")

    assert hd.unlock_requests() == ["signed_unlock", "page_unlock", "go_unlock"]
    assert hd.calls[-1] == "free_link"


def test_go_api_unlocked_but_undecryptable_is_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    hd = _HDHive()
    hd.signed_unlock = _Response(200, {"success": False})
    hd.page_unlock = {"response": {"success": False}}
    _install(monkeypatch, hd)

    def _decrypt_fails(*_args: Any, **_kwargs: Any) -> dict:
        raise ValueError("解密动作已更新")

    monkeypatch.setattr(service, "decrypt_data", _decrypt_fails)

    result = service.unlock_resource("demo", "115")

    assert result.get("success") is True and not result.get("full_url")
    assert hd.unlock_requests() == ["signed_unlock", "page_unlock", "go_unlock"]


def test_without_signed_session_uncertain_says_retry_unlocks_again(monkeypatch: pytest.MonkeyPatch) -> None:
    # 没有签名会话就查不了「是不是已经解锁」：提示里不能说重试不会再扣分
    hd = _HDHive()
    hd.page_unlock = HDHiveActionResultUnclear("返回空结果")
    hd.free_link = {}
    _install(monkeypatch, hd, signed=False)

    with pytest.raises(HDHiveUnlockUncertain) as info:
        service.unlock_resource("demo", "115")

    assert info.value.retry_checks_first is False
    assert hd.unlock_requests() == ["page_unlock"]
    assert "signed_url" not in hd.calls


def test_handshake_failure_means_the_unlock_request_was_not_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    posted: list[str] = []

    class _Client:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_Client":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def post(self, url: str, **_kwargs: Any) -> Any:
            posted.append(url)
            raise AssertionError("握手失败后不应发解锁请求")

    def _handshake_fails(**_kwargs: Any) -> Any:
        raise httpx.ReadTimeout("握手超时", request=_REQ)

    monkeypatch.setattr(service.httpx, "Client", _Client)
    monkeypatch.setattr(service, "handshake_secure_session", _handshake_fails)

    with pytest.raises(service._SignedRequestNotSent):
        service._signed_resource_request(context=CONTEXT, operation="unlock", slug="demo", encrypted_value="cipher")

    assert posted == []


# ---- 资源页接口（Server Action）本身也不能在结果说不准时重发 ----

FLIGHT_OK = '0:["$@1",["x",null]]\n1:{"response":{"success":true,"data":{"url":"https://115cdn.com/s/swdemo"}}}\n'
FLIGHT_EMPTY = '0:["$@1",["x",null]]\n'


class _ActionClient:
    def __init__(self, answers: list[Any]) -> None:
        self.answers = answers
        self.posts = 0

    def get(self, url: str, **_kwargs: Any) -> httpx.Response:
        return httpx.Response(200, text="<html></html>", request=httpx.Request("GET", url))

    def post(self, _url: str, **_kwargs: Any) -> httpx.Response:
        self.posts += 1
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def _install_actions(monkeypatch: pytest.MonkeyPatch, fake: _ActionClient) -> None:
    @contextmanager
    def _session():
        yield fake

    monkeypatch.setattr(client, "_get_session_or_raise", _session)
    monkeypatch.setattr(client, "get_resource_unlock_action_id", lambda **_kwargs: "unlock-action")
    monkeypatch.setattr(client, "invalidate_resource_unlock_action_id_cache", lambda *_args: None)
    monkeypatch.setattr(client, "get_resource_url_action_id", lambda **_kwargs: "url-action")
    monkeypatch.setattr(client, "invalidate_resource_url_action_id_cache", lambda *_args: None)
    monkeypatch.setattr(client, "clear_token", lambda: None)
    monkeypatch.setattr(client, "get_token", lambda **_kwargs: "token")


def _http(status: int, text: str) -> httpx.Response:
    return httpx.Response(status, text=text, request=_REQ)


def test_page_unlock_with_empty_result_is_sent_once(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _ActionClient([_http(200, FLIGHT_EMPTY), _http(200, FLIGHT_OK), _http(200, FLIGHT_OK)])
    _install_actions(monkeypatch, fake)

    with pytest.raises(HDHiveActionResultUnclear):
        client.unlock_resource_v2(slug="demo", referer_path="/resource/demo")

    assert fake.posts == 1


@pytest.mark.parametrize("unclear", [httpx.ReadTimeout("读超时", request=_REQ), _http(502, "Bad Gateway")], ids=["读超时", "502"])
def test_page_unlock_unclear_errors_are_sent_once(monkeypatch: pytest.MonkeyPatch, unclear: Any) -> None:
    fake = _ActionClient([unclear, _http(200, FLIGHT_OK)])
    _install_actions(monkeypatch, fake)

    with pytest.raises(HDHiveActionResultUnclear):
        client.unlock_resource_v2(slug="demo", referer_path="/resource/demo")

    assert fake.posts == 1


def test_page_unlock_connect_error_is_raised_as_is(monkeypatch: pytest.MonkeyPatch) -> None:
    # 连接都没建好：请求肯定没发出去，原样抛给上层，上层可以换旧接口
    fake = _ActionClient([httpx.ConnectError("连不上", request=_REQ)])
    _install_actions(monkeypatch, fake)

    with pytest.raises(httpx.ConnectError):
        client.unlock_resource_v2(slug="demo", referer_path="/resource/demo")

    assert fake.posts == 1


def test_page_unlock_retries_after_session_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    # 401 是请求被拒、没有执行：重新登录后重发一次是安全的，保留
    fake = _ActionClient([_http(401, "unauthorized"), _http(200, FLIGHT_OK)])
    _install_actions(monkeypatch, fake)

    payload = client.unlock_resource_v2(slug="demo", referer_path="/resource/demo")

    assert payload["response"]["success"] is True
    assert fake.posts == 2


def test_resource_link_lookup_still_refreshes_the_action_after_an_empty_result(monkeypatch: pytest.MonkeyPatch) -> None:
    # 查链接不扣分：空结果照旧刷新动作 ID 后再查
    fake = _ActionClient([_http(200, FLIGHT_EMPTY), _http(200, FLIGHT_OK)])
    _install_actions(monkeypatch, fake)

    payload = client.get_resource_url_v2(slug="demo", referer_path="/resource/demo")

    assert payload["response"]["success"] is True
    assert fake.posts == 2
