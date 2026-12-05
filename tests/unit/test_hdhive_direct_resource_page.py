from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tg_bot.features.hdhive import callbacks, parser, service

SLUG = "d2a78d256f4a45be96c6599e706aef7b"
DIRECT_RESOURCE = {
    "id": 149271,
    "title": "九门 (2026)",
    "url": "https://115cdn.com/s/demo?password=abcd",
    "access_code": "abcd",
    "full_url": "https://115cdn.com/s/demo?password=abcd",
    "remark": "S01E01-E21 4K WEB-DL",
    "website": "115",
    "unlock_points": 0,
    "tv_id": 116528,
    "poster_path": "/poster.jpg",
}


class _DirectResourceService:
    @staticmethod
    def unlock_resource(*_args: object, **_kwargs: object) -> dict:
        raise AssertionError("existing direct URL must not be unlocked again")

    @staticmethod
    def get_resource_url(*_args: object, **_kwargs: object) -> dict:
        raise AssertionError("existing direct URL must not be fetched again")

    @staticmethod
    def build_full_url(data: dict) -> str:
        return str(data.get("full_url") or data.get("url") or "")

    @staticmethod
    def is_115_url(_url: str) -> bool:
        return False


class _RecordingViews:
    def __init__(self, rendered: list[str]) -> None:
        self.rendered = rendered

    def build_result_message(
        self,
        _tok: str,
        url: str,
        _pan_type: str,
        _res_info: dict,
    ) -> tuple[str, dict[str, list[object]]]:
        self.rendered.append(url)
        return "done", {"inline_keyboard": []}


class _NoopTask:
    def cancel(self) -> None:
        return None


class _NoopStop:
    def set(self) -> None:
        return None


class _Progress:
    message_id = 77

    def __init__(self) -> None:
        self.failed: list[str] = []
        self.finished: list[tuple[str, object, bool]] = []

    def start_heartbeat(self, **_kwargs: object) -> tuple[_NoopTask, _NoopStop]:
        return _NoopTask(), _NoopStop()

    async def step(self, *_args: object, **_kwargs: object) -> None:
        return None

    async def set_with_kb(self, *_args: object, **_kwargs: object) -> None:
        return None

    async def finish_with_kb(self, text: str, reply_markup: object, *, keep_title: bool = True) -> int:
        self.finished.append((text, reply_markup, keep_title))
        return self.message_id

    async def done_fail(self, text: str) -> None:
        self.failed.append(text)


def _direct_resource_html() -> str:
    flight = (
        '6:["$","$L1f",null,{"slug":'
        + json.dumps(SLUG)
        + ',"data":'
        + json.dumps(DIRECT_RESOURCE, ensure_ascii=False, separators=(",", ":"))
        + ',"error":"$undefined"}]'
    )
    return f"<script>self.__next_f.push([1,{json.dumps(flight, ensure_ascii=False)}])</script>"


def _direct_resource_proof_challenge_html() -> str:
    payload = {
        "slug": SLUG,
        "data": {},
        "error": {
            "success": False,
            "code": "action_proof_challenge_failed",
            "message": "请求错误",
            "description": "请求错误",
            "data": None,
        },
    }
    flight = '6:["$","$L1f",null,' + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "]"
    return f"<script>self.__next_f.push([1,{json.dumps(flight, ensure_ascii=False)}])</script>"


def test_extract_direct_resource_data_from_current_flight_contract() -> None:
    assert parser.extract_resource_page_data(_direct_resource_html(), slug=SLUG) == DIRECT_RESOURCE


def test_extract_direct_resource_payload_preserves_proof_challenge_error() -> None:
    payload = parser.extract_resource_page_payload(_direct_resource_proof_challenge_html(), slug=SLUG)

    assert payload == {
        "slug": SLUG,
        "data": {},
        "error": {
            "success": False,
            "code": "action_proof_challenge_failed",
            "message": "请求错误",
            "description": "请求错误",
            "data": None,
        },
    }


def test_extract_direct_resource_payload_skips_same_slug_child_object() -> None:
    wrong_child = {"slug": SLUG, "data": {"title": "WRONG nested"}}
    direct_page = {"slug": SLUG, "data": DIRECT_RESOURCE, "error": "$undefined"}
    flight = "6:" + json.dumps(
        {"child": wrong_child, "page": direct_page},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    html = f"<script>self.__next_f.push([1,{json.dumps(flight, ensure_ascii=False)}])</script>"

    assert parser.extract_resource_page_payload(html, slug=SLUG) == direct_page


def test_fetch_main_page_adapts_direct_resource_to_group_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "fetch_page", lambda _url: SimpleNamespace(text=_direct_resource_html()))

    group_data, media_info = service.fetch_main_page(f"https://hdhive.com/resource/115/{SLUG}")

    assert group_data == {
        "115": [
            {
                **DIRECT_RESOURCE,
                "slug": SLUG,
                "is_unlocked": True,
            }
        ]
    }
    assert media_info == {"name": "九门", "year": "2026", "type": ""}


def test_fetch_main_page_raises_typed_error_for_direct_resource_proof_challenge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page_url = f"https://hdhive.com/resource/115/{SLUG}"
    monkeypatch.setattr(
        service,
        "fetch_page",
        lambda _url: SimpleNamespace(text=_direct_resource_proof_challenge_html()),
    )

    with pytest.raises(service.HDHiveSecurityChallengeRequired) as caught:
        service.fetch_main_page(page_url)

    assert caught.value.page_url == page_url
    assert caught.value.challenge_path == "/security-check"


@pytest.mark.asyncio
async def test_fetch_job_reuses_resource_page_full_url_without_api_refetch(monkeypatch: pytest.MonkeyPatch) -> None:
    rendered: list[str] = []

    progress = _Progress()
    monkeypatch.setattr(callbacks, "_service_module", lambda: _DirectResourceService)
    monkeypatch.setattr(callbacks, "_views_module", lambda: _RecordingViews(rendered))

    await callbacks._hdhive_fetch_job(
        pm=progress,  # type: ignore[arg-type]
        chat_id=11,
        user_id=22,
        message_id=77,
        tok="token",
        pan_type="115",
        slug=SLUG,
        res_info=dict(DIRECT_RESOURCE),
        media_info={"name": "九门", "year": "2026", "type": ""},
        do_unlock=False,
        job_id="job",
    )

    assert progress.failed == []
    assert rendered == [DIRECT_RESOURCE["full_url"]]
    # 链接页就是最终回执：整页写入、不挂进度标题，之后不会再被 done_ok 覆盖。
    assert progress.finished == [("done", {"inline_keyboard": []}, False)]
