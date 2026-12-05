import json
from types import SimpleNamespace

import pytest

from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.share_sources import ShareSources
from notifier.tracked_delivery import TrackedDelivery
from ports.app_context import bind_ctx, reset_ctx
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_automations import Drive, advance
from tests.integration.media_workflows.test_directory_analysis_surface import Catalog
from tests.media_workflows_support import build_test_app

pytestmark = pytest.mark.asyncio
LINK = "https://115.com/s/fixture?password=secret-fixture"


async def test_bot_entry_preserves_explicit_recognition_hints(monkeypatch):
    from unittest.mock import AsyncMock

    from tg_bot.features.share import bot_organization

    admit = AsyncMock(return_value=["job"])
    monkeypatch.setattr(bot_organization, "native_selected", lambda: True)
    monkeypatch.setattr(bot_organization, "get_native_subscription_backend", lambda: SimpleNamespace(bot_organization=SimpleNamespace(admit=admit)))
    assert await bot_organization.admit_message(
        {"kind": "share", "share_url": LINK, "tmdb_id": 21, "season": 0, "media_type": "tv", "hint_text": "Example"},
        chat_id=1,
        user_id=2,
        message_id=3,
        update_id="4",
    )
    assert {key: admit.call_args.kwargs.get(key) for key in ("tmdb_id", "season", "media_type", "hint_text")} == {
        "tmdb_id": 21,
        "season": 0,
        "media_type": "tv",
        "hint_text": "Example",
    }


async def test_real_parser_passes_tmdb_url_identity_to_bot_task(monkeypatch):
    from unittest.mock import AsyncMock

    from tg_bot.common.parser import parse_incoming_text
    from tg_bot.features.share import bot_organization

    admit = AsyncMock(return_value=["job"])
    monkeypatch.setattr(bot_organization, "native_selected", lambda: True)
    monkeypatch.setattr(bot_organization, "get_native_subscription_backend", lambda: SimpleNamespace(bot_organization=SimpleNamespace(admit=admit)))
    parsed = parse_incoming_text("Example https://www.themoviedb.org/movie/21 " + LINK)
    assert await bot_organization.admit_message(parsed, chat_id=1, user_id=2, message_id=3, update_id="4")
    assert admit.call_args.kwargs["tmdb_id"] == 21 and admit.call_args.kwargs["media_type"] == "movie"
    assert not parsed.get("http_other_urls")


async def test_bot_freezes_recognition_for_share_analysis(tmp_path):
    path = tmp_path / "hints.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: Drive())
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture:account")).binding_id
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"bot_organization": {"enabled": True, "target": {"binding_id": binding, "root_id": "23"}}}, "tester")
        args = dict(chat_id=37, user_id=10, update_id="33", message_id=11, urls=[LINK], tmdb_id=21, season=0, media_type="tv", hint_text="Example")
        (job_id,) = await runtime.bot_organization.admit(**args)
        assert await runtime.runner.run_once()
        job = await runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (job_id,))
        child = await runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE parent_job_id=? AND kind='share.analyze'", (job_id,))
        assert (
            json.loads(child[0])["recognition"] == json.loads(job[0])["recognition"] == {"tmdb_id": 21, "season": 0, "media_type": "tv", "hint_text": "Example"}
        )


@pytest.mark.parametrize(
    ("action", "silent", "multiple", "unknown"),
    [
        ("organize", False, False, False),
        ("generate_strm", True, False, False),
        ("subscribe_and_organize", True, False, False),
        ("subscribe_and_organize", False, True, False),
        ("subscribe_and_organize", False, False, True),
    ],
)
async def test_bot_admitted_share_flows(tmp_path, monkeypatch, action, silent, multiple, unknown):
    path = tmp_path / "bot.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = Drive()
    filenames = ["Known.Film.2022.1080p.mkv", "Known.Film.2022.1080p.chs.srt", "Unrelated.srt"]
    if multiple:
        filenames.append("Possible.Film.2019.1080p.mkv")
    if unknown:
        filenames.extend(["Unknown.mkv", "Unknown.srt"])
    drive.source = {str(index + 101): {"id": str(index + 101), "name": name, "is_dir": False, "size": 20} for index, name in enumerate(filenames)}

    async def page(self, credential, parent, cursor):
        assert credential == {"share_code": "fixture", "receive_code": "secret-fixture"}
        assert parent == "0" and cursor is None
        return list(drive.source.values()), None, True

    monkeypatch.setattr(ShareSources, "page", page)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
    runtime = app.state.media_workflows
    calls = []

    async def send(*args, **kwargs):
        calls.append(kwargs["json_payload"])
        return {"ok": True, "result": {"message_id": len(calls)}}

    original_init = TrackedDelivery.__init__
    # The runtime passes its production Telegram transport; every tracked delivery here goes to the recording fake instead.
    monkeypatch.setattr(TrackedDelivery, "__init__", lambda self, settings, call=None: original_init(self, settings, call=send))
    runtime.notification_settings = lambda: SimpleNamespace(TG_CHAT_ID="999", TG_BOT_TOKEN="fixture-token", NOTIFIER_TYPE="telegram")

    class GenreCatalog(Catalog):
        async def fetch_detail(self, *args, **kwargs):
            base = await super().fetch_detail(*args, **kwargs)
            return {**base, "genres": [{"id": 18, "name": "Drama"}]}

    ctx_token = bind_ctx(SimpleNamespace(tmdb_gateway=GenreCatalog()))
    try:
        async with app.router.lifespan_context(app):
            now = [runtime.jobs.clock()]
            # 投递队列也走同一个假时钟：它默认按真实时间记 available_at，机器一卡真实时间跑到假时钟前面，下面按假时钟就领不到投递。
            runtime.jobs.clock = runtime.runner._clock = runtime.outbox.clock = lambda: now[0]
            binding = (await runtime.library.confirm_binding(None, "principal", "fixture:account")).binding_id
            drive.add(CloudEntry(binding, "23", "0", "Library", True, 0, None, None, None))
            patch = {
                "bot_organization": {"enabled": True, "action": action, "silent_mode": silent, "target": {"binding_id": binding, "root_id": "23"}},
                "search": {"sources": [{"id": "manual", "enabled": True}]},
                "organization": {
                    "rules": [
                        {
                            "rule_id": "drama",
                            "genre_ids": [18],
                            "category_template": "Drama",
                            "title_template": "{title}",
                            "file_template": "{title}.{resolution}{extension}",
                        }
                    ]
                },
                "strm": {"base_url": "https://media.example.test"},
                "playback": {"share_output_root": str(tmp_path / "output")},
            }
            config = await runtime.config.get()
            assert "bot_organization" in config["values"], "missing bot automatic organization settings"
            async with runtime.db.transaction() as tx:
                await runtime.config.update_in(tx, config["revision"], patch, "admin:test")
            messages = dict(chat_id=-1234567, user_id=79, message_id=12, update_id="100", urls=[LINK, LINK])
            admitted = await runtime.bot_organization.admit(**messages)
            assert len(admitted) == 1
            assert await runtime.bot_organization.admit(**{**messages, "update_id": "101"}) == admitted
            result = await advance(runtime, now, admitted[0])
            assert result["state"] == "succeeded", result
            expected_action = "organize" if multiple or unknown else action
            assert result["result"]["action"] == expected_action
            if action == "generate_strm":
                assert drive.received == []
                assert len(list((tmp_path / "output").rglob("*.strm"))) == 1
            else:
                assert result["result"]["unmatched_files"] == int(unknown)
                assert drive.received == ["101", *(["104"] if multiple else []), "102"]
                files = {item.name: item for item in drive.entries.values() if not item.is_dir}
                assert files["Known Film.1080p.mkv"].parent_id == files["Known Film.1080p.chs.srt"].parent_id
                assert any(item.is_dir and item.name == "Drama" for item in drive.entries.values())
            assert bool(await runtime.db.fetchone("SELECT 1 FROM mw_subscriptions")) == (expected_action == "subscribe_and_organize")
            if expected_action == "subscribe_and_organize":
                stored = await runtime.subscriptions.get(result["result"]["subscription_id"], "library:default", private=True)
                assert len(stored["manual_sources"]) == 1
            outbox = await runtime.db.fetchall("SELECT payload_json FROM mw_outbox WHERE job_id=?", (admitted[0],))
            phases = [json.loads(row[0])["phase"] for row in outbox]
            assert sorted(phases) == (["finished"] if silent else ["finished", "queued", "started"])
            for _ in range(6):
                await runtime.delivery.run_once(now[0])
            assert calls and all(call["chat_id"] == "-1234567" for call in calls)
            assert any("完成" in call["text"] for call in calls)
            assert all("secret-fixture" not in call["text"] for call in calls)
    finally:
        reset_ctx(ctx_token)


async def test_authorized_dispatch_preserves_manual_route_and_separates_mixed_links(monkeypatch):
    from tg_bot.app import dispatch_message
    from tg_bot.features.share import bot_organization

    admitted = []
    manual = []

    class Commands:
        enabled = True

        async def admit(self, **kwargs):
            admitted.append(kwargs)
            return ["job"] if self.enabled else []

    commands = Commands()
    monkeypatch.setattr(bot_organization, "native_selected", lambda: True)
    monkeypatch.setattr(bot_organization, "get_native_subscription_backend", lambda: SimpleNamespace(bot_organization=commands))

    async def handle_text(**kwargs):
        manual.append(kwargs["parsed"])

    monkeypatch.setattr(dispatch_message, "handle_text", handle_text)
    message = dict(msg={"message_id": 17}, chat_id=42, user_id=22, chat_type="private", update_id="100")
    await dispatch_message.dispatch_message_payload(**message, text=LINK)
    assert len(admitted) == 1 and not manual
    assert (admitted[0]["chat_id"], admitted[0]["user_id"], admitted[0]["message_id"], admitted[0]["update_id"]) == (42, 22, 17, "100")
    await dispatch_message.dispatch_message_payload(**message, text=LINK + "\nhttps://example.com/article")
    assert len(admitted) == 2 and len(manual) == 1
    assert not manual[0]["share_urls"] and manual[0]["http_other_urls"] == ["https://example.com/article"]
    commands.enabled = False
    await dispatch_message.dispatch_message_payload(**message, text=LINK)
    assert len(manual) == 2 and (manual[-1].get("share_url") or manual[-1].get("share_urls"))


async def test_distinct_links_are_ordered_and_message_replay_after_reopen_reuses_admission(tmp_path):
    path = tmp_path / "ordered.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: Drive())
    args = dict(chat_id=37, user_id=10, update_id="33", message_id=11, urls=[LINK, "https://115.com/s/other", LINK])
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        commands = NativeSubscriptionBackend(runtime).bot_organization
        assert await commands.admit(**args) == []
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture:account")).binding_id
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"bot_organization": {"enabled": True, "target": {"binding_id": binding, "root_id": "23"}}}, "tester")
        ids = await commands.admit(**args)
        assert len(ids) == 2
        second = await runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (ids[1],))
        assert json.loads(second[0])["predecessor"] == ids[0]
        assert "secret-fixture" not in second[0]
    reopened = build_test_app(path, enabled=True, drive_factory=lambda _: Drive())
    async with reopened.router.lifespan_context(reopened):
        next_runtime = reopened.state.media_workflows
        assert await next_runtime.bot_organization.admit(**{**args, "update_id": "99"}) == ids
        count = await next_runtime.db.fetchone("SELECT COUNT(*) FROM mw_jobs WHERE kind='bot.organization'")
        assert count[0] == 2


async def test_original_chat_receipt_checks_rotated_token_even_when_default_channel_changes():
    from ports.notification_delivery import NotificationContent

    sent = []
    settings = SimpleNamespace(TG_CHAT_ID="999", TG_BOT_TOKEN="one", NOTIFIER_TYPE="telegram")

    async def send(*args, **kwargs):
        sent.append(kwargs["json_payload"]["chat_id"])
        return {"ok": True, "result": {"message_id": 120}}

    transport = TrackedDelivery(lambda: settings, call=send)
    plan = transport.prepare(NotificationContent("e", "任务", "完成"), (transport.reply_channel(-654),))
    settings.TG_CHAT_ID = "777"
    assert (await transport.send_part(plan.parts[0])).state == "sent"
    settings.TG_BOT_TOKEN = "two"
    assert (await transport.send_part(plan.parts[0])).code == "NOTIFICATION_TARGET_CHANGED"
    assert sent == ["-654"]
