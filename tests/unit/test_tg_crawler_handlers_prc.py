from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tg_bot.common.callback_codec import pack
from tg_bot.features.crawler import handlers


def _callback(data: str) -> dict[str, object]:
    return {
        "id": "cb-1",
        "data": data,
        "message": {"message_id": 501, "chat": {"id": 1001, "type": "private"}},
        "from": {"id": 2002},
    }


def test_enabled_targets_from_cfg_parses_string_false() -> None:
    cfg = SimpleNamespace(deliver_115_enabled="false", deliver_cd2_enabled="0")

    assert handlers._enabled_targets_from_cfg(cfg) == (False, False)


def test_crawler_root_panel_omits_queue_run_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config

    sent: list[dict[str, object]] = []

    async def _capture_send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        sent.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_cd2_enabled=False,
            deliver_115_save_path="/115",
            deliver_cd2_save_path="",
        ),
    )
    monkeypatch.setattr(handlers, "tg_send_message", _capture_send)

    asyncio.run(handlers.handle_cmd_crawler(1, 2, "private", ""))

    assert sent
    text = str(sent[0]["text"])
    kb = sent[0]["reply_markup"]
    kb_text = str(kb)
    assert "🕷 采集投递" in text
    assert "📋 采集计划" in kb_text
    assert "🆕 最近入库" in kb_text
    assert "🔎 搜索条目" in kb_text
    assert "🚀 投递条目" in kb_text
    assert "🔎 配置检查" in kb_text
    assert "⬅️ 返回主菜单" in kb_text
    assert "/crun" not in text
    assert "立即执行" not in text
    assert "处理队列" not in text


@pytest.mark.asyncio
async def test_crawler_plans_button_renders_plan_list_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list[dict[str, object]] = []

    async def _capture_edit(chat_id: int, message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    async def _answer(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _capture_edit)
    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plans", {})))

    assert edits
    assert "📋 采集计划" in str(edits[-1]["text"])
    assert "➕ 新建计划" in str(edits[-1]["reply_markup"])
    assert "返回" in str(edits[-1]["reply_markup"])


@pytest.mark.asyncio
async def test_crawler_search_and_deliver_help_buttons_render_guidance(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list[str] = []

    async def _capture_edit(_chat_id: int, _message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        del reply_markup
        edits.append(text)

    async def _answer(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _capture_edit)
    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "search_help", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "deliver_help", {})))

    assert "🔎 搜索条目" in edits[0]
    assert "/csearch <关键词|ID>" in edits[0]
    assert "🚀 投递条目" in edits[1]
    assert "/cdeliver <ID> [115|cd2]" in edits[1]


@pytest.mark.asyncio
async def test_crawler_config_check_redacts_sensitive_values(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config

    edits: list[str] = []

    async def _capture_edit(_chat_id: int, _message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        del reply_markup
        edits.append(text)

    async def _answer(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            enabled=True,
            planner_enabled=True,
            web_access_enabled=True,
            browser_engine="chromium",
            deliver_115_enabled=True,
            deliver_115_save_path="/115",
            deliver_cd2_enabled=True,
            deliver_cd2_base_url="https://cd2.example",
            deliver_cd2_save_path="/cd2",
            deliver_cd2_api_key="SHOULD_NOT_LEAK",
            sehuatang_cookie="COOKIE_SHOULD_NOT_LEAK",
            token="TOKEN_SHOULD_NOT_LEAK",
            webhook_secret="SECRET_SHOULD_NOT_LEAK",
            password="PASSWORD_SHOULD_NOT_LEAK",
            deliver_notify_enabled=True,
            deliver_notify_success=True,
            deliver_notify_failed=True,
            sources=("sehuatang", "t66y", "x1080x"),
        ),
    )
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _capture_edit)
    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "config", {})))

    assert edits
    text = edits[-1]
    assert "🔎 Crawler 配置检查" in text
    assert "Crawler：✅启用" in text
    assert "CD2：✅启用 · url=已配置" in text
    lowered = text.lower()
    assert "api_key" not in lowered
    assert "cookie" not in lowered
    assert "token" not in lowered
    assert "secret" not in lowered
    assert "password" not in lowered
    assert "SHOULD_NOT_LEAK" not in text


@pytest.mark.asyncio
async def test_crawler_help_button_omits_crun(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list[str] = []

    async def _capture_edit(_chat_id: int, _message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        del reply_markup
        edits.append(text)

    async def _answer(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _capture_edit)
    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "help", {})))

    assert edits
    assert "/crawler" in edits[-1]
    assert "/crun" not in edits[-1]
    assert "立即执行" not in edits[-1]


@pytest.mark.asyncio
async def test_enqueue_delivery_parses_string_false_notify_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config
    import services.crawler.delivery_enqueue as delivery_enqueue
    from services.crawler.delivery_enqueue import RankedDeliveryResult
    from services.crawler.delivery_target import DeliveryTarget

    captured: dict[str, object] = {}

    async def _enqueue_ranked_delivery(_pool, article_id, target, notify_enabled=None, *, mode="auto"):
        captured["article_id"] = article_id
        captured["target"] = target
        captured["notify_enabled"] = notify_enabled
        captured["mode"] = mode
        return RankedDeliveryResult(queued=True, requested_article_id=str(article_id), selected_article_id=str(article_id))

    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_cd2_enabled=False,
            deliver_115_save_path="/downloads",
            deliver_notify_enabled="false",
        ),
    )
    monkeypatch.setattr(delivery_enqueue, "enqueue_ranked_delivery", _enqueue_ranked_delivery)
    monkeypatch.setattr(handlers, "_default_115_directory_cid", lambda: None)

    ok, _message = await handlers._enqueue_delivery(
        object(),
        item={"article_id": "1", "magnet": "magnet:?xt=urn:btih:abc"},
        deliver_to="115",
    )

    assert ok is True
    assert isinstance(captured["target"], DeliveryTarget)
    assert captured["target"].provider == "115"
    assert captured["target"].directory_cid is None
    assert captured["target"].save_path is None
    assert captured["notify_enabled"] is False
    assert captured["mode"] == "auto"


@pytest.mark.asyncio
async def test_enqueue_delivery_reports_no_deliverable_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config
    import services.crawler.delivery_enqueue as delivery_enqueue
    from services.crawler.delivery_enqueue import RankedDeliveryResult

    async def _enqueue_ranked_delivery(_pool, article_id, target, notify_enabled=None, *, mode="auto"):  # noqa: ANN001, ARG001
        return RankedDeliveryResult(
            queued=False,
            requested_article_id=str(article_id),
            error_code="NO_DELIVERABLE_CANDIDATE",
            error_message="no_deliverable_candidate",
        )

    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_cd2_enabled=False,
            deliver_115_save_path="/downloads",
            deliver_notify_enabled=True,
        ),
    )
    monkeypatch.setattr(delivery_enqueue, "enqueue_ranked_delivery", _enqueue_ranked_delivery)
    monkeypatch.setattr(handlers, "_default_115_directory_cid", lambda: None)

    ok, message = await handlers._enqueue_delivery(
        object(),
        item={"article_id": "1"},
        deliver_to="115",
    )

    assert ok is False
    assert message == "该条目及同番号候选均没有可投递磁力链接"
