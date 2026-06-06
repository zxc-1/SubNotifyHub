from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tg_bot.features.share import share_usecase


@pytest.mark.asyncio
async def test_ensure_existing_subscription_task_logs_create_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    details: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def fake_build_subscribe_payload(**kwargs: Any) -> dict[str, Any]:
        seen["build_kwargs"] = kwargs
        return {"payload": kwargs}

    async def fake_create_mediahelp_sub_task(payload: dict[str, Any]) -> tuple[bool, str]:
        seen["payload"] = payload
        return False, "remote unavailable"

    def fake_detail(*args: Any, **kwargs: Any) -> None:
        details.append((args, kwargs))

    monkeypatch.setattr(share_usecase, "build_subscribe_payload", fake_build_subscribe_payload)
    monkeypatch.setattr(share_usecase, "create_mediahelp_sub_task", fake_create_mediahelp_sub_task)
    monkeypatch.setattr(share_usecase, "biz", SimpleNamespace(detail=fake_detail))

    await share_usecase._ensure_existing_subscription_task(  # noqa: SLF001
        tmdb_id=123,
        exists={"raw": {"name": "已有订阅", "media_type": "tv"}},
        season=2,
        mt="tv",
        inferred_mt="",
        picked={"title": "Picked Title", "year": 2026, "media_type": "tv"},
        share_title="分享标题",
        share_url="https://example.invalid/s/abc",
    )

    assert seen["build_kwargs"]["tmdbid"] == 123
    assert seen["build_kwargs"]["season"] == 2
    assert seen["payload"]["payload"]["name"] == "Picked Title"
    assert details
    assert "确保订阅存在未完成" in str(details[0][0][0])
    assert details[0][1]["detail"] == "remote unavailable"
