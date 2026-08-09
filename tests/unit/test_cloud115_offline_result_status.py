from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.common.outmsg import TgOutMessage
from tg_bot.features.cloud115.flow_types import Cloud115OfflineState


async def _noop_async(*_args, **_kwargs) -> None:
    return None


def _events_for(urls: list[str]) -> list[dict[str, object]]:
    return [{"url": url, "pre": "submit", "cnt": 1, "key": url} for url in urls]


def _patch_submit_runtime(monkeypatch, *, failed_urls: set[str]):
    from integrations.cloud115 import client as client_module
    from tg_bot.features.cloud115 import offline_submit_usecase as usecase

    async def _prepare(command):
        return Cloud115OfflineState(label="115 默认目录", cookie="cookie"), None

    async def _apply_dedup(**kwargs):
        urls = list(kwargs["urls"])
        return SimpleNamespace(
            filtered=urls,
            skipped=[],
            events=_events_for(urls),
            prompt_infos=[],
            prompt_msgs=[],
            early_msgs=None,
        )

    class _FakeCloud115Client:
        def __init__(self, cookie: str) -> None:
            self.cookie = cookie
            self.closed = False

        async def add_offline_url(self, url: str, wp_path_id=None):
            if url in failed_urls:
                raise RuntimeError(f"boom for {url}")
            return {"state": True, "data": {"name": "ok"}}

        async def close(self) -> None:
            self.closed = True

    captured: dict[str, object] = {}

    def _build_receipts(command, state):
        captured["failed"] = list(state.failed)
        captured["succeeded"] = list(state.succeeded)
        return [TgOutMessage.plain("receipt")]

    monkeypatch.setattr(usecase, "prepare_offline_command", _prepare)
    monkeypatch.setattr(usecase, "_offline_dedup_flow_module", lambda: SimpleNamespace(apply_dedup=_apply_dedup))
    monkeypatch.setattr(usecase, "resolve_target_directory", _noop_async)
    monkeypatch.setattr(usecase, "maybe_poll_submit_confirmation", _noop_async)
    monkeypatch.setattr(usecase, "build_offline_receipts", _build_receipts)
    monkeypatch.setattr(client_module, "Cloud115Client", _FakeCloud115Client)
    return usecase, captured


@pytest.mark.asyncio
async def test_offline_result_marks_partial_failure_and_keeps_failed_detail(monkeypatch) -> None:
    bad_url = "https://bad.example/file.bin"
    good_url = "https://good.example/file.bin"
    usecase, captured = _patch_submit_runtime(monkeypatch, failed_urls={bad_url})

    result = await usecase.handle_cloud115_offline_result(10, [bad_url, good_url], user_id=20)

    assert result.error_code == "partial_failure"
    assert result.terminal is True
    assert [message.text for message in result.messages] == ["receipt"]
    assert captured["failed"] == [(bad_url, f"boom for {bad_url}")]
    assert captured["succeeded"]
    assert captured["succeeded"][0]["url"] == good_url


@pytest.mark.asyncio
async def test_offline_result_marks_submit_failed_when_every_submit_fails(monkeypatch) -> None:
    bad_urls = ["https://bad.example/one.bin", "https://bad.example/two.bin"]
    usecase, captured = _patch_submit_runtime(monkeypatch, failed_urls=set(bad_urls))

    result = await usecase.handle_cloud115_offline_result(10, bad_urls, user_id=20)

    assert result.error_code == "submit_failed"
    assert captured["failed"] == [(url, f"boom for {url}") for url in bad_urls]
    assert captured["succeeded"] == []


@pytest.mark.asyncio
async def test_offline_result_marks_invalid_input_for_empty_url_list() -> None:
    from tg_bot.features.cloud115 import offline_submit_usecase as usecase

    result = await usecase.handle_cloud115_offline_result(10, ["  "], user_id=20)

    assert result.error_code == "invalid_input"
    assert result.terminal is True
    assert "未识别到离线链接" in result.messages[0].text


@pytest.mark.asyncio
async def test_offline_result_marks_missing_cookie(monkeypatch) -> None:
    from tg_bot.features.cloud115 import offline_submit_usecase as usecase

    async def _prepare(command):
        return Cloud115OfflineState(label="115 默认目录", cookie=""), None

    monkeypatch.setattr(usecase, "prepare_offline_command", _prepare)

    result = await usecase.handle_cloud115_offline_result(10, ["https://example.test/file.bin"], user_id=20)

    assert result.error_code == "missing_cookie"
    assert "CLOUD115_COOKIE" in result.messages[0].text


@pytest.mark.asyncio
async def test_offline_result_treats_throttle_early_message_as_non_error(monkeypatch) -> None:
    from tg_bot.features.cloud115 import offline_submit_usecase as usecase

    early_msgs = [TgOutMessage.plain("ℹ️ 已忽略重复提交（2 秒内）")]

    async def _prepare(command):
        return Cloud115OfflineState(label="115 默认目录", cookie="cookie"), early_msgs

    monkeypatch.setattr(usecase, "prepare_offline_command", _prepare)

    result = await usecase.handle_cloud115_offline_result(10, ["https://example.test/file.bin"], user_id=20)

    assert result.error_code is None
    assert result.messages == early_msgs


@pytest.mark.asyncio
async def test_offline_result_treats_dedup_early_message_as_non_error(monkeypatch) -> None:
    from integrations.cloud115 import client as client_module
    from tg_bot.features.cloud115 import offline_submit_usecase as usecase

    early_msgs = [TgOutMessage.plain("⏭️ 已跳过重复链接")]

    async def _prepare(command):
        return Cloud115OfflineState(label="115 默认目录", cookie="cookie"), None

    async def _apply_dedup(**_kwargs):
        return SimpleNamespace(
            filtered=[],
            skipped=["https://example.test/file.bin"],
            events=[],
            prompt_infos=[],
            prompt_msgs=[],
            early_msgs=early_msgs,
        )

    class _ClientShouldNotBeConstructed:
        def __init__(self, *_args, **_kwargs) -> None:
            raise AssertionError("dedup-only early result must not construct Cloud115Client")

    monkeypatch.setattr(usecase, "prepare_offline_command", _prepare)
    monkeypatch.setattr(usecase, "_offline_dedup_flow_module", lambda: SimpleNamespace(apply_dedup=_apply_dedup))
    monkeypatch.setattr(client_module, "Cloud115Client", _ClientShouldNotBeConstructed)

    result = await usecase.handle_cloud115_offline_result(10, ["https://example.test/file.bin"], user_id=20)

    assert result.error_code is None
    assert result.messages == early_msgs
