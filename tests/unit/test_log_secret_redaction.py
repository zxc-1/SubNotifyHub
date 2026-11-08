"""日志里不能出现 Emby API Key 这类放在 URL 查询串里的密钥。

2026-11-08 在本机生产容器的日志里查到：通知流水线每处理一条入库就把带完整 ``api_key=`` 的 Emby 海报地址写进日志
（72 小时 184 次）；httpx 异常信息也带完整请求 URL。格式化器对最终输出兜底脱敏，调用点本身也不再写出密钥。
"""

from __future__ import annotations

import json
import logging
import sys

import pytest

from core.logging.formatter_builders import BizTextFormatter, JsonLineFormatter
from core.secret_mask import redact_secrets_in_text

KEY = "e3ac9731b2c4d5e6f708192a3b4c5d6e"
URL = f"http://emby:8096/Items/551023/Images/Primary?tag=abc&api_key={KEY}"


def _record(msg: str, *, kv: dict | None = None, exc: bool = False) -> logging.LogRecord:
    exc_info = None
    if exc:
        try:
            raise RuntimeError(f"Client error '401 Unauthorized' for url '{URL}'")
        except RuntimeError:
            exc_info = sys.exc_info()
    record = logging.LogRecord("notifier.service.pipeline_extract", logging.INFO, __file__, 1, msg, (), exc_info)
    if kv is not None:
        record.kv = kv
    return record


@pytest.mark.parametrize("style", ["classic", "columns"])
def test_text_formatter_redacts_keys_in_message_fields_and_tracebacks(style: str) -> None:
    formatter = BizTextFormatter(style=style, use_color=False)

    out = formatter.format(_record(f"海报地址 {URL}", kv={"地址": URL}, exc=True))

    assert KEY not in out
    assert "api_key=***" in out
    assert "tag=abc" in out


def test_json_formatter_redacts_keys() -> None:
    out = JsonLineFormatter().format(_record(f"海报地址 {URL}", kv={"地址": URL}, exc=True))

    assert KEY not in out
    payload = json.loads(out)
    assert "api_key=***" in payload["message"] and "api_key=***" in payload["kv"]["地址"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (URL, "http://emby:8096/Items/551023/Images/Primary?tag=abc&api_key=***"),
        ("http://e/Items?X-Emby-Token=abc123&Limit=5", "http://e/Items?X-Emby-Token=***&Limit=5"),
        ("http://e/x?API_KEY=abc123", "http://e/x?API_KEY=***"),
        ("http://e/x?access_token=abc&token=def", "http://e/x?access_token=***&token=***"),
        ("http://e/x?Token=abc", "http://e/x?Token=***"),
        ("https://api.telegram.org/bot123456:AAbbCC_dd-ee/sendPhoto", "https://api.telegram.org/bot***/sendPhoto"),
        # 名字就是密钥的日志字段也脱敏；泛指的 token 只在查询串里处理
        ("Emby 配置 api_key=abc123 地址=http://e", "Emby 配置 api_key=*** 地址=http://e"),
        ("回调 token=abc123 token_hash=abcd1234 tag=abc", "回调 token=abc123 token_hash=abcd1234 tag=abc"),
        ("my_api_key=abc", "my_api_key=abc"),
        ("http://e/x?tokens_left=3&page=2", "http://e/x?tokens_left=3&page=2"),
        ("没有密钥的普通文字", "没有密钥的普通文字"),
    ],
)
def test_redact_secrets_in_text(text: str, expected: str) -> None:
    assert redact_secrets_in_text(text) == expected


def test_cover_url_log_lines_do_not_contain_the_key(caplog: pytest.LogCaptureFixture) -> None:
    from types import SimpleNamespace

    from notifier.service import pipeline_extract

    meta = SimpleNamespace(emby_primary_url=None, emby_backdrop_url=None, emby_image_url=None)
    caplog.set_level(logging.INFO)
    original = (pipeline_extract._build_emby_primary_url_for_item, pipeline_extract._build_emby_backdrop_url_for_item)
    try:
        pipeline_extract._build_emby_primary_url_for_item = lambda *_args: URL
        pipeline_extract._build_emby_backdrop_url_for_item = lambda *_args: URL.replace("Primary", "Backdrop/0")
        pipeline_extract._populate_emby_cover_urls(meta, {}, SimpleNamespace())
    finally:
        pipeline_extract._build_emby_primary_url_for_item, pipeline_extract._build_emby_backdrop_url_for_item = original

    # 地址本身留给后续下载海报用，只是日志里不写密钥
    assert meta.emby_primary_url == URL
    logged = [str(getattr(record, "kv", {}).get("地址", "")) for record in caplog.records if "Emby" in record.getMessage()]
    assert len(logged) == 2
    assert all(KEY not in value and "api_key=***" in value for value in logged)


def test_poster_wall_never_sends_key_bearing_urls_to_the_browser() -> None:
    from services.pages.view_models import _fill_posters

    result = _fill_posters([URL, "/poster_cache/abc.jpg", "https://image.tmdb.org/t/p/w500/x.jpg"], target=2)

    assert result == ["/poster_cache/abc.jpg", "https://image.tmdb.org/t/p/w500/x.jpg"]
