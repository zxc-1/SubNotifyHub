"""115 离线提交：链接已经交给 115 以后超时，按「结果不确定」告诉用户，不再报成「提交失败」。

客户端的 30 秒总时限（TimeoutError）或 SDK 里的读超时，请求可能已经到了 115、任务已经建上。以前回执写「❌ 离线提交失败」，
用户重发：磁力会被 115 回「任务已存在」再报一次失败，HTTP 链接可能建出第二个任务。
连接超时（ConnectTimeout）时请求还没发出去，照常算失败。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Optional

import pytest

from tg_bot.features.cloud115 import offline_receipts, offline_submit_flow
from tg_bot.features.cloud115.flow_types import Cloud115OfflineCommand, Cloud115OfflineState

UNCERTAIN = "115 没有及时回应，可能已经提交：先到 115 离线列表看看，没有再重发"
URLS = [f"https://example.test/file{i}.mkv" for i in range(4)]
ReadTimeout = type("ReadTimeout", (Exception,), {})
WriteTimeout = type("WriteTimeout", (Exception,), {})
ConnectTimeout = type("ConnectTimeout", (Exception,), {})


@pytest.mark.parametrize(
    "error",
    [TimeoutError("cloud115 add_url timeout after 30.0s"), ReadTimeout("timed out"), WriteTimeout("timed out")],
    ids=["wait-for", "read-timeout", "write-timeout"],
)
def test_timeout_after_sending_is_uncertain(error: Exception) -> None:
    assert offline_submit_flow._parse_submit_error(error) == UNCERTAIN


def test_connect_timeout_is_a_plain_failure() -> None:
    assert offline_submit_flow._parse_submit_error(ConnectTimeout("connect timed out")) == "connect timed out"


class _Client:
    def __init__(self, errors: dict[str, Optional[Exception]]) -> None:
        self.errors = errors

    async def add_offline_url(self, url: str, wp_path_id: Optional[int] = None) -> Any:
        error = self.errors.get(url)
        if error is not None:
            raise error
        return {"state": True, "task_id": 1}


@pytest.mark.asyncio
async def test_submit_records_uncertain_reason_for_timed_out_link() -> None:
    state = Cloud115OfflineState(label="默认目录", dedup_result=SimpleNamespace(filtered=URLS[:2]))
    command = Cloud115OfflineCommand(chat_id=1, urls=URLS[:2], user_id=2)

    await offline_submit_flow.submit_filtered_urls(_Client({URLS[0]: TimeoutError("cloud115 add_url timeout after 30.0s")}), command=command, state=state)

    assert state.failed == [(URLS[0], UNCERTAIN)]
    assert [item["url"] for item in state.succeeded] == [URLS[1]]


def _no_copy_kb(url: str, chat_id: int, user_id: int, **_kwargs: Any) -> dict[str, Any]:
    return {"inline_keyboard": []}


def test_small_batch_receipt_says_result_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(offline_receipts, "_copy_link_kb", _no_copy_kb)
    state = Cloud115OfflineState(label="默认目录", failed=[(URLS[0], UNCERTAIN), (URLS[1], "登录已失效（请先 /115login 刷新）")])
    command = Cloud115OfflineCommand(chat_id=1, urls=URLS[:2], user_id=2)

    out = offline_receipts.build_offline_receipts(command, state)

    assert out[0].text.splitlines()[0] == "⚠️ 提交结果不确定"
    assert f"⚠️ 原因：{UNCERTAIN}" in out[0].text
    assert out[1].text.splitlines()[0] == "❌ 离线提交失败"


def test_summary_receipt_groups_uncertain_links_and_does_not_say_not_submitted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(offline_receipts, "_copy_link_kb", _no_copy_kb)
    state = Cloud115OfflineState(label="默认目录", failed=[(url, UNCERTAIN) for url in URLS])
    command = Cloud115OfflineCommand(chat_id=1, urls=URLS, user_id=2)

    out = offline_receipts.build_offline_receipts(command, state)

    failed_text = out[1].text
    assert "❌ 失败列表（4）" in failed_text
    assert "未提交" not in failed_text
    assert "115 没有及时回应（可能已经提交，先到 115 离线列表看看）" in failed_text
