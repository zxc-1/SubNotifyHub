from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest

from services.crawler import run_handlers
from services.crawler.usecases import _resp_err, _resp_ok


def _install_fake_cd2_module(
    monkeypatch: pytest.MonkeyPatch,
    *,
    verify_exc: Exception | None = None,
    verify_cd2_error_message: str | None = None,
) -> dict[str, object]:
    seen: dict[str, object] = {}

    class FakeCd2Error(Exception):
        pass

    class FakeCd2Config:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            seen["config_kwargs"] = kwargs

    class FakeCd2Client:
        def __init__(self, config) -> None:
            seen["client_config"] = config

        async def verify(self) -> None:
            seen["verify_called"] = True
            if verify_cd2_error_message is not None:
                raise FakeCd2Error(verify_cd2_error_message)
            if verify_exc is not None:
                raise verify_exc

    fake_module = types.ModuleType("integrations.cd2_client")
    fake_module.Cd2Client = FakeCd2Client
    fake_module.Cd2Config = FakeCd2Config
    fake_module.Cd2Error = FakeCd2Error
    monkeypatch.setitem(sys.modules, "integrations.cd2_client", fake_module)
    return seen


@pytest.mark.asyncio
async def test_test_cd2_builds_config_with_request_priority_and_success_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url=" https://global-base.example ",
        deliver_cd2_url=" https://global-url.example ",
        deliver_cd2_mode=" ",
        deliver_cd2_username=" global-user ",
        deliver_cd2_password=" global-pass ",
        deliver_cd2_grpc_addr=" global-grpc:50051 ",
        deliver_cd2_token=" global-token ",
        deliver_cd2_api_key=" global-api-key ",
        deliver_cd2_save_path=" /global/save/path ",
        deliver_cd2_auto_mkdir=True,
        deliver_cd2_cloud_name=" global-cloud ",
        deliver_cd2_cloud_account_id=" global-account ",
    )
    seen = _install_fake_cd2_module(monkeypatch)

    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    resp = await run_handlers.test_cd2(
        cfg={
            "url": " https://request-url.example ",
            "api_key": " request-api-key ",
            "username": " request-user ",
            "password": " request-pass ",
            "grpc_addr": " request-grpc:50051 ",
            "cloudName": " request-cloud ",
            "cloudAccountId": " request-account ",
        },
        resp_ok=_resp_ok,
        resp_err=_resp_err,
    )

    assert seen["verify_called"] is True
    assert seen["config_kwargs"] == {
        "mode": "cloudapi",
        "base_url": "https://request-url.example",
        "username": "request-user",
        "password": "request-pass",
        "grpc_addr": "request-grpc:50051",
        "token": "request-api-key",
        "default_dir": "/global/save/path",
        "auto_mkdir": True,
        "cloud_name": "request-cloud",
        "cloud_account_id": "request-account",
    }
    assert resp == _resp_ok({"status": "OK", "message": "✅ CD2 可用：已成功连接并读取根目录"})


@pytest.mark.asyncio
async def test_test_cd2_prefers_primary_keys_and_preserves_auto_mkdir_override_semantics(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url=" https://global-base.example ",
        deliver_cd2_url=" https://global-url.example ",
        deliver_cd2_mode=" grpc ",
        deliver_cd2_username=" global-user ",
        deliver_cd2_password=" global-pass ",
        deliver_cd2_grpc_addr=" global-grpc:50051 ",
        deliver_cd2_token=" global-token ",
        deliver_cd2_api_key=" global-api-key ",
        deliver_cd2_save_path=" /global/save/path ",
        deliver_cd2_auto_mkdir=True,
        deliver_cd2_cloud_name=" global-cloud ",
        deliver_cd2_cloud_account_id=" global-account ",
    )
    seen = _install_fake_cd2_module(monkeypatch)

    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    await run_handlers.test_cd2(
        cfg={
            "base_url": " https://request-base.example ",
            "url": " https://request-url.example ",
            "mode": " cloudapi ",
            "token": " request-token ",
            "api_key": " request-api-key ",
            "auto_mkdir": False,
            "cloud_name": " request-cloud-primary ",
            "cloudName": " request-cloud-alias ",
            "cloud_account_id": " request-account-primary ",
            "cloudAccountId": " request-account-alias ",
            "default_dir": " /request/ignored ",
        },
        resp_ok=_resp_ok,
        resp_err=_resp_err,
    )

    assert seen["config_kwargs"] == {
        "mode": "cloudapi",
        "base_url": "https://request-base.example",
        "username": "global-user",
        "password": "global-pass",
        "grpc_addr": "global-grpc:50051",
        "token": "request-token",
        "default_dir": "/global/save/path",
        "auto_mkdir": False,
        "cloud_name": "request-cloud-primary",
        "cloud_account_id": "request-account-primary",
    }


@pytest.mark.asyncio
async def test_test_cd2_prefers_global_primary_base_url_and_token_when_request_omits_them(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url=" https://global-primary-base.example ",
        deliver_cd2_url=" https://global-alias-base.example ",
        deliver_cd2_mode="cloudapi",
        deliver_cd2_username="global-user",
        deliver_cd2_password="global-pass",
        deliver_cd2_grpc_addr="global-grpc:50051",
        deliver_cd2_token=" global-primary-token ",
        deliver_cd2_api_key=" global-alias-token ",
        deliver_cd2_save_path="/global/save/path",
        deliver_cd2_auto_mkdir=True,
        deliver_cd2_cloud_name="global-cloud",
        deliver_cd2_cloud_account_id="global-account",
    )
    seen = _install_fake_cd2_module(monkeypatch)

    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    await run_handlers.test_cd2(
        cfg={"username": "request-user"},
        resp_ok=_resp_ok,
        resp_err=_resp_err,
    )

    assert seen["config_kwargs"]["base_url"] == "https://global-primary-base.example"
    assert seen["config_kwargs"]["token"] == "global-primary-token"


@pytest.mark.asyncio
async def test_test_cd2_falls_back_to_global_alias_url_and_api_key_when_primary_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url=" ",
        deliver_cd2_url=" https://global-alias-base.example ",
        deliver_cd2_mode="cloudapi",
        deliver_cd2_username="global-user",
        deliver_cd2_password="global-pass",
        deliver_cd2_grpc_addr="global-grpc:50051",
        deliver_cd2_token=" ",
        deliver_cd2_api_key=" global-alias-token ",
        deliver_cd2_save_path="/global/save/path",
        deliver_cd2_auto_mkdir=True,
        deliver_cd2_cloud_name="global-cloud",
        deliver_cd2_cloud_account_id="global-account",
    )
    seen = _install_fake_cd2_module(monkeypatch)

    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    await run_handlers.test_cd2(
        cfg=None,
        resp_ok=_resp_ok,
        resp_err=_resp_err,
    )

    assert seen["config_kwargs"]["base_url"] == "https://global-alias-base.example"
    assert seen["config_kwargs"]["token"] == "global-alias-token"


@pytest.mark.asyncio
async def test_test_cd2_maps_cd2_error_to_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url="https://global-base.example",
        deliver_cd2_url="https://global-url.example",
        deliver_cd2_mode="cloudapi",
        deliver_cd2_username="global-user",
        deliver_cd2_password="global-pass",
        deliver_cd2_grpc_addr="global-grpc:50051",
        deliver_cd2_token="global-token",
        deliver_cd2_api_key="global-api-key",
        deliver_cd2_save_path="/global/save/path",
        deliver_cd2_auto_mkdir=True,
        deliver_cd2_cloud_name="global-cloud",
        deliver_cd2_cloud_account_id="global-account",
    )
    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)
    seen = _install_fake_cd2_module(monkeypatch, verify_cd2_error_message="bad config")

    resp = await run_handlers.test_cd2(
        cfg={"base_url": "https://request-base.example"},
        resp_ok=_resp_ok,
        resp_err=_resp_err,
    )

    assert seen["verify_called"] is True
    assert resp == _resp_err("CD2_INVALID", "bad config")


@pytest.mark.asyncio
async def test_test_cd2_maps_unexpected_exception_to_test_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url="https://global-base.example",
        deliver_cd2_url="https://global-url.example",
        deliver_cd2_mode="cloudapi",
        deliver_cd2_username="global-user",
        deliver_cd2_password="global-pass",
        deliver_cd2_grpc_addr="global-grpc:50051",
        deliver_cd2_token="global-token",
        deliver_cd2_api_key="global-api-key",
        deliver_cd2_save_path="/global/save/path",
        deliver_cd2_auto_mkdir=True,
        deliver_cd2_cloud_name="global-cloud",
        deliver_cd2_cloud_account_id="global-account",
    )
    seen = _install_fake_cd2_module(monkeypatch, verify_exc=RuntimeError("boom"))

    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    resp = await run_handlers.test_cd2(
        cfg={"base_url": "https://request-base.example"},
        resp_ok=_resp_ok,
        resp_err=_resp_err,
    )

    assert seen["verify_called"] is True
    assert resp == _resp_err("CD2_TEST_FAILED", "CD2 测试失败：boom")
