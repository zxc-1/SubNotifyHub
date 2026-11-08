from __future__ import annotations

import builtins
import sys
import types
from types import SimpleNamespace
from typing import Any

import pytest

from services.crawler import run_handlers
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.usecases import _resp_err, _resp_ok


def _build_run_service(
    *,
    resp_ok: Any = _resp_ok,
    resp_err: Any = _resp_err,
) -> CrawlerRunService:
    async def _unexpected_get_pool(_request: Any) -> Any:
        raise AssertionError("test_cd2 不该请求 pool")

    return CrawlerRunService(
        context=CrawlerHandlerContext(
            request=None,
            get_pool=_unexpected_get_pool,
            resp_ok=resp_ok,
            resp_err=resp_err,
        ),
    )


def _install_fake_cd2_module(
    monkeypatch: pytest.MonkeyPatch,
    *,
    verify_exc: Exception | None = None,
    verify_cd2_error_message: str | None = None,
    verify_result: dict[str, object] | None = None,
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
            self.config = config

        async def verify(self) -> dict[str, object]:
            seen["verify_called"] = True
            if verify_cd2_error_message is not None:
                raise FakeCd2Error(verify_cd2_error_message)
            if verify_exc is not None:
                raise verify_exc
            if verify_result is not None:
                return verify_result
            # 与真实 Cd2Client.verify 一致：返回实际探测的目录（default_dir，未配置时为 "/"）。
            return {"ok": True, "path": self.config.kwargs["default_dir"] or "/"}

        async def aclose(self) -> None:
            seen["closed"] = True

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
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg={
            "url": " https://request-url.example ",
            "api_key": " request-api-key ",
            "username": " request-user ",
            "password": " request-pass ",
            "grpc_addr": " request-grpc:50051 ",
            "cloudName": " request-cloud ",
            "cloudAccountId": " request-account ",
        },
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
    assert resp == _resp_ok({"status": "OK", "message": "✅ CD2 可用：已连接并读取目录 /global/save/path"})


@pytest.mark.asyncio
async def test_test_cd2_closes_transient_grpc_client_in_finally(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url="https://global-base.example",
        deliver_cd2_url="https://global-url.example",
        deliver_cd2_mode="grpc",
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
    seen = _install_fake_cd2_module(monkeypatch)
    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    resp = await run_handlers.test_cd2(
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg={"mode": "grpc", "grpc_addr": "request-grpc:50051", "token": "request-token"},
    )

    assert seen["verify_called"] is True
    assert seen["closed"] is True
    assert resp == _resp_ok({"status": "OK", "message": "✅ CD2 可用：已连接并读取目录 /global/save/path"})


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
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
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
async def test_test_cd2_parses_string_false_auto_mkdir_like_runtime_config(monkeypatch: pytest.MonkeyPatch) -> None:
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
    seen = _install_fake_cd2_module(monkeypatch)
    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    await run_handlers.test_cd2(
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg={"auto_mkdir": "false"},
    )

    assert seen["config_kwargs"]["auto_mkdir"] is False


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
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg={"username": "request-user"},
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
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg=None,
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
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg={"base_url": "https://request-base.example"},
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
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg={"base_url": "https://request-base.example"},
    )

    assert seen["verify_called"] is True
    assert resp == _resp_err("CD2_TEST_FAILED", "CD2 测试失败：boom")


@pytest.mark.asyncio
async def test_test_cd2_maps_cd2_module_import_failure_to_test_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import = builtins.__import__

    def _raising_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "integrations.cd2_client":
            raise RuntimeError("broken cd2 import")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _raising_import)

    resp = await run_handlers.test_cd2(
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        cfg={"base_url": "https://request-base.example"},
    )

    assert resp == _resp_err("CD2_TEST_FAILED", "CD2 测试失败：broken cd2 import")


@pytest.mark.asyncio
async def test_test_cd2_says_missing_save_dir_will_be_created(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = SimpleNamespace(
        deliver_cd2_base_url="http://127.0.0.1:19798",
        deliver_cd2_url="",
        deliver_cd2_mode="cloudapi",
        deliver_cd2_username="user",
        deliver_cd2_password="pass",
        deliver_cd2_grpc_addr="",
        deliver_cd2_token="",
        deliver_cd2_api_key="",
        deliver_cd2_save_path="/115open/新目录",
        deliver_cd2_auto_mkdir=True,
        deliver_cd2_cloud_name="",
        deliver_cd2_cloud_account_id="",
    )
    _install_fake_cd2_module(monkeypatch, verify_result={"ok": True, "path": "/115open", "missing_dir": "/115open/新目录"})
    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: cur)

    resp = await run_handlers.test_cd2(run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err), cfg={})

    assert resp == _resp_ok({"status": "OK", "message": "✅ CD2 可用：已连接并读取目录 /115open；保存目录 /115open/新目录 还不存在，第一次投递时会自动创建"})
