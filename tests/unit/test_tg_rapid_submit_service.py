from __future__ import annotations

import importlib
from types import SimpleNamespace
from typing import Any

import pytest


def _service():
    try:
        return importlib.import_module("tg_bot.features.rapid.service")
    except ModuleNotFoundError as exc:  # pragma: no cover - RED guard
        pytest.fail(f"rapid service module missing: {exc}")


def test_detect_supported_providers_and_reject_115_even_when_explicit() -> None:
    service = _service()

    cases = {
        "https://pan.quark.cn/s/qid": "quark_share",
        "https://drive.uc.cn/s/uid": "uc_share",
        "https://pan.baidu.com/s/1abc": "baidu_share",
        "https://www.123pan.com/s/abc": "123_share",
        "https://cloud.189.cn/t/abc": "189_share",
        "https://pan.xunlei.com/s/abc": "thunder_share",
        "https://mypikpak.com/s/abc": "pikpak_share",
    }
    for url, provider in cases.items():
        assert service.detect_supported_provider(url) == provider
        assert service.is_supported_rapid_share_url(url)

    assert service.detect_supported_provider("https://115.com/s/swfdibe3wrb") is None
    assert not service.is_supported_rapid_share_url("https://115.com/s/swfdibe3wrb")
    assert service.detect_supported_provider("https://115.com/s/swfdibe3wrb", explicit=True) is None
    assert not service.is_supported_rapid_share_url("https://115.com/s/swfdibe3wrb", explicit=True)
    assert service.detect_supported_provider("https://example.com/a") is None


def test_parse_rapid_input_extracts_first_supported_url_and_dir_override() -> None:
    service = _service()

    parsed = service.parse_rapid_input("请转存 https://pan.quark.cn/s/qid dir:12345")

    assert parsed.url == "https://pan.quark.cn/s/qid"
    assert parsed.target_cid_override == "12345"
    assert parsed.provider == "quark_share"


def test_resolve_target_dir_uses_override_then_cloud115_default_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service()

    assert service.resolve_target_dir("12345").cid == "12345"
    assert service.resolve_target_dir("12345").label == "单次指定目录 (cid=12345)"

    monkeypatch.setattr(
        service,
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_DIR_MODE="custom",
            CLOUD115_TARGET_WP_PATH_ID="67890",
            CLOUD115_TARGET_WP_PATH_NAME="电影",
        ),
    )
    custom = service.resolve_target_dir(None)
    assert custom.cid == "67890"
    assert custom.label == "自定义：电影 (cid=67890)"

    monkeypatch.setattr(
        service,
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_DIR_MODE="default",
            CLOUD115_TARGET_WP_PATH_ID="67890",
            CLOUD115_TARGET_WP_PATH_NAME="电影",
        ),
    )
    default = service.resolve_target_dir(None)
    assert default.cid == "0"
    assert default.label == "115 默认目录"


def test_resolve_target_dir_logs_settings_error_and_uses_default(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service = _service()

    def _raise_settings_error() -> None:
        raise RuntimeError("settings unavailable")

    monkeypatch.setattr(service, "get_settings", _raise_settings_error)

    with caplog.at_level("DEBUG", logger=service.__name__):
        default = service.resolve_target_dir(None)

    assert default.cid == "0"
    assert default.label == "115 默认目录"
    assert "Failed to resolve Rapid target directory settings" in caplog.text
    assert "settings unavailable" in caplog.text


@pytest.mark.asyncio
async def test_submit_rapid_share_calls_facade_without_obsolete_options() -> None:
    service = _service()
    calls: list[dict[str, Any]] = []

    class FakeFacade:
        async def submit_share(self, **kwargs: Any):
            calls.append(kwargs)
            return SimpleNamespace(task_id="netdisk-rapid-1", status="pending")

    outcome = await service.submit_rapid_share(
        "https://pan.quark.cn/s/qid",
        facade=FakeFacade(),
        target_cid="12345",
    )

    assert outcome.ok is True
    assert outcome.task_id == "netdisk-rapid-1"
    assert outcome.status == "pending"
    assert outcome.provider == "quark_share"
    assert outcome.target_cid == "12345"
    assert calls == [
        {
            "raw_url": "https://pan.quark.cn/s/qid",
            "password": None,
            "target_cid": "12345",
            "target_type": "115_normal",
        }
    ]


@pytest.mark.asyncio
async def test_submit_rapid_share_reports_runtime_unavailable_without_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service()
    monkeypatch.setattr(service, "get_rapid_facade", lambda: None)

    outcome = await service.submit_rapid_share("https://pan.quark.cn/s/qid?token=abc")

    assert outcome.ok is False
    assert outcome.error_code == "NETDISK_RAPID_RUNTIME_UNAVAILABLE"
    assert "token=abc" not in outcome.error_message
    assert "https://" not in outcome.error_message


def test_redact_rapid_text_hides_tokens_cookies_and_urls() -> None:
    service = _service()

    text = service.redact_rapid_text("Cookie: UID=secret; Bearer abc.def token=xyz https://download.example.com/file")

    assert "secret" not in text
    assert "abc.def" not in text
    assert "token=xyz" not in text
    assert "https://download.example.com/file" not in text
    assert "[REDACTED" in text


def test_parse_rapid_input_extracts_share_password() -> None:
    service = _service()

    parsed = service.parse_rapid_input("https://pan.baidu.com/s/1abc 提取码：abcd dir=222")

    assert parsed.url == "https://pan.baidu.com/s/1abc"
    assert parsed.password == "abcd"
    assert parsed.target_cid_override == "222"


def test_parse_rapid_input_accepts_current_115_directory_id() -> None:
    parsed = _service().parse_rapid_input("https://pan.quark.cn/s/qid dir=3547616818325620298")

    assert parsed.target_cid_override == "3547616818325620298"


@pytest.mark.parametrize("separator", ["", " "])
def test_parse_rapid_input_keeps_chinese_access_code_out_of_url(separator: str) -> None:
    parsed = _service().parse_rapid_input(f"分享 https://cloud.189.cn/t/abc{separator}（访问码：abcd）")

    assert parsed.url == "https://cloud.189.cn/t/abc"
    assert parsed.password == "abcd"


@pytest.mark.asyncio
async def test_submit_rapid_share_passes_password_to_facade() -> None:
    service = _service()
    calls: list[dict[str, Any]] = []

    class FakeFacade:
        async def submit_share(self, **kwargs: Any):
            calls.append(kwargs)
            return SimpleNamespace(task_id="netdisk-rapid-pwd", status="pending")

    outcome = await service.submit_rapid_share(
        "https://pan.baidu.com/s/1abc",
        facade=FakeFacade(),
        password="abcd",
    )

    assert outcome.ok is True
    assert calls[0]["password"] == "abcd"


@pytest.mark.asyncio
async def test_single_probed_file_uses_its_ref_instead_of_provider_root() -> None:
    calls: list[dict[str, Any]] = []

    class Facade:
        async def submit_share(self, **kwargs: Any):
            pytest.fail("the already probed file must not be resubmitted as a share directory")

        async def submit_selection(self, **kwargs: Any):
            calls.append(kwargs)
            return [SimpleNamespace(task_id="file-task", status="pending")]

    result = await _service().submit_rapid_share("https://pan.baidu.com/s/1abc", facade=Facade(), target_cid="12345", password="abcd", entry_ref="file-ref")

    assert result.task_id == "file-task"
    assert calls == [{"raw_url": "https://pan.baidu.com/s/1abc", "password": "abcd", "refs": ["file-ref"], "target_cid": "12345", "target_type": "115_normal"}]
