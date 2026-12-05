import sqlite3
import time
from types import SimpleNamespace

import httpx
import pytest

from tests.integration.media_workflows.test_native_entrypoints import native_env as _native_env
from tests.integration.media_workflows.test_native_entrypoints import prohibit_mediahelp as _prohibit_mediahelp

native_env = _native_env  # noqa: F811
prohibit_mediahelp = _prohibit_mediahelp  # noqa: F811


@pytest.fixture(autouse=True)
def offline_telegram(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("A native Telegram test reached external HTTP")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", unexpected_request)


@pytest.fixture
def choice_db(tmp_path, monkeypatch):
    from tg_bot.storage import db

    path = tmp_path / "choices.sqlite"
    monkeypatch.setattr(db, "_db_path", lambda: str(path))
    try:
        yield path
    finally:
        db.close_db()


async def registered_command(name, argument="", *, chat_id=1, user_id=99):
    from tg_bot.app.feature_registry import CommandRegistry
    from tg_bot.features import mediahelp

    registry = CommandRegistry()
    mediahelp.register_commands(registry, chat_id=chat_id, user_id=user_id, chat_type="group", args=argument.split(), arg_text=argument)
    await registry.routes[name]()


@pytest.mark.asyncio
async def test_native_tg_search_menu_run_batch_and_share_without_legacy_calls(native_env, prohibit_mediahelp, monkeypatch):
    from application.usecases.subscription_entrypoints import library_actor
    from tg_bot.features.mediahelp import handlers
    from tg_bot.features.share import share_usecase

    db, backend, values = native_env
    # /search 没配 TMDB Key 时直接回原因、不去搜；这里搜索本身换成了替身，只需要「已配置」
    values.TMDB_API_KEY = "fixture-tmdb-key"
    messages = []

    async def send(_chat_id, text, **_options):
        messages.append(text)

    async def search(query, *, max_candidates):
        return [SimpleNamespace(tmdb_id=32, media_type="movie", title="Fixture Film", year=2024, extra={})]

    monkeypatch.setattr(handlers, "have_token", prohibit_mediahelp)
    monkeypatch.setattr(handlers, "mh_execute_subscription", prohibit_mediahelp)
    monkeypatch.setattr(handlers, "create_mediahelp_sub_task", prohibit_mediahelp)
    monkeypatch.setattr("forward_bridge.sub_cache.mh_list_subscriptions", prohibit_mediahelp)
    monkeypatch.setattr(share_usecase, "have_token", prohibit_mediahelp)
    monkeypatch.setattr(share_usecase, "_mh_update_subscription_and_add_link", prohibit_mediahelp)
    monkeypatch.setattr(handlers, "tg_send_message", send)
    monkeypatch.setattr(handlers, "search_candidates_via_tmdb", search)
    await registered_command("search", "Fixture")
    assert "TMDB 搜索结果" in messages[-1]
    assert await db.fetchall("SELECT tmdb_id FROM mw_subscriptions") == []
    await registered_command("s", "Fixture")
    assert "订阅已受理" in messages[-1]
    assert (await db.fetchone("SELECT created_by FROM mw_subscriptions"))[0] == "tg:99"
    await registered_command("sub")
    assert "共 1 条" in messages[-1]
    await registered_command("run", "32")
    assert "执行已受理" in messages[-1]
    await registered_command("run", "sub:all")
    assert "批量执行已受理" in messages[-1]
    jobs = await db.fetchall("SELECT kind FROM mw_jobs")
    assert {row[0] for row in jobs} == {"subscription.run", "subscription.batch_run"}
    actors = await db.fetchall("SELECT DISTINCT actor_key FROM mw_idempotency WHERE operation IN ('subscription.run','subscription.batch_run')")
    assert [row[0] for row in actors] == ["tg:99"]
    receipt = await share_usecase.handle_share_link(
        1,
        32,
        "https://115.com/s/sw7k8i3zois?password=abcd",
        media_type="movie",
        picked={"title": "Fixture Film"},
    )
    assert "已保存 115 分享来源" in receipt.text
    assert "本次未提交运行。可用 /run m32 执行" in receipt.text
    row = await db.fetchone("SELECT subscription_id,json_array_length(manual_sources_json) AS source_count FROM mw_subscriptions WHERE tmdb_id=32")
    assert row["source_count"] == 1
    subscription = await backend.get(library_actor("tg", "99"), row["subscription_id"])
    assert subscription["lifecycle"] == "active"
    assert subscription["effective_sources"] == ["manual", "pansou"]
    assert len(await db.fetchall("SELECT kind FROM mw_jobs")) == len(jobs)


@pytest.mark.asyncio
async def test_share_without_explicit_type_reuses_local_subscription_after_cache_loss(native_env, prohibit_mediahelp, monkeypatch):
    from tg_bot.features import share
    from tg_bot.features.share import share_usecase

    db, _, _ = native_env
    lookups = []

    async def tmdb_detail(tmdb_id):
        lookups.append(tmdb_id)
        return {"media_type": "tv"}

    monkeypatch.setattr(share_usecase, "fetch_tmdb_detail", tmdb_detail)
    for boundary in ("have_token", "get_sub_entry", "refresh_sub_cache", "_mh_update_subscription_and_add_link", "create_mediahelp_sub_task"):
        monkeypatch.setattr(share_usecase, boundary, prohibit_mediahelp)

    first = "https://115.com/s/firstfixture"
    second = "https://115cdn.com/s/secondfixture"
    receipt = await share.handle_share_link(7, 44, first)
    assert "已保存 115 分享来源" in receipt.text, receipt.text
    assert "本次未提交运行。订阅已暂停，请先在订阅管理中恢复，再用 /run t44 执行" in receipt.text
    assert lookups == [44]
    for link in (second, first):
        receipt = await share.handle_share_link(7, 44, link, picked={"media_type": "tv", "title": "Fixture Show"})
        assert "已保存 115 分享来源" in receipt.text
    assert lookups == [44]
    definitions = await db.fetchall("SELECT media_type,tmdb_id,json_array_length(manual_sources_json) FROM mw_subscriptions")
    assert [tuple(row) for row in definitions] == [("tv", 44, 2)]
    assert await db.fetchall("SELECT job_id FROM mw_jobs") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_id,user_id,chat_type", [(-51, 7, "group"), (8, 8, "private")])
async def test_share_app_records_sender_for_direct_and_multiple_links(native_env, monkeypatch, chat_id, user_id, chat_type):
    from tg_bot.app import handlers_share

    db, _, _ = native_env
    messages = []

    async def send(recipient, text, **options):
        assert recipient == chat_id
        messages.append(text)

    monkeypatch.setattr(handlers_share, "tg_send_message_ret", send)
    await handlers_share.handle_share(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        parsed={"tmdb_id": 500, "season": 0, "share_url": "https://115.com/s/senderfixture"},
    )
    await handlers_share.run_share_urls(
        chat_id=chat_id, user_id=user_id, share_urls=["https://115.com/s/batchfixture"], tmdb_id=501, season=0, hint_text=None, hint_text_raw=None
    )
    assert len(messages) == 2 and all("已保存" in message for message in messages)
    rows = await db.fetchall("SELECT tmdb_id,created_by,json_extract(selection_json,'$.seasons[0]') FROM mw_subscriptions ORDER BY tmdb_id")
    assert [tuple(row) for row in rows] == [(500, f"tg:{user_id}", 0), (501, f"tg:{user_id}", 0)]
    actors = await db.fetchall("SELECT DISTINCT actor_key FROM mw_idempotency")
    assert [row[0] for row in actors] == [f"tg:{user_id}"]


@pytest.mark.asyncio
@pytest.mark.parametrize("expired", [False, True])
async def test_native_search_choice_checks_pending_age_and_confirms_selected_item(native_env, choice_db, prohibit_mediahelp, monkeypatch, expired):
    from tg_bot.common import progress
    from tg_bot.features import share
    from tg_bot.features.mediahelp import handlers
    from tg_bot.features.share import callbacks

    db, _, values = native_env
    values.TMDB_API_KEY = "fixture-tmdb-key"  # 同上：/search 先要求已配置 TMDB Key
    menus, edits, answers = [], [], []

    async def send(_chat_id, text, **options):
        menus.append(options["reply_markup"]["inline_keyboard"])

    async def edit(_chat_id, _message_id, text, **options):
        edits.append(text)
        return True

    async def ack(*args):
        answers.append(args)

    async def search(query, *, max_candidates):
        return [SimpleNamespace(tmdb_id=number, media_type="movie", title=f"Fixture {number}", year=2024, extra={}) for number in (32, 44)]

    async def run_now(job, **options):
        await job

    monkeypatch.setattr(handlers, "search_candidates_via_tmdb", search)
    monkeypatch.setattr(handlers, "have_token", prohibit_mediahelp)
    monkeypatch.setattr(handlers, "tg_send_message", send)
    monkeypatch.setattr(callbacks._deps(), "have_token", prohibit_mediahelp)
    monkeypatch.setattr(callbacks._deps(), "create_mediahelp_sub_task", prohibit_mediahelp)
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", ack)
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", edit)
    monkeypatch.setattr(callbacks, "spawn_bg_task", run_now)
    monkeypatch.setattr(progress, "tg_edit_message_clear_kb", edit)
    monkeypatch.setattr(progress, "tg_edit_message_kb", edit)

    await registered_command("s", "Fixture", chat_id=-51, user_id=7)
    data = menus[-1][1][0]["callback_data"]
    token = data.split(":")[1]
    if expired:
        with sqlite3.connect(choice_db) as connection:
            connection.execute("UPDATE pending_choice SET created_at=? WHERE token=?", (int(time.time()) - 1801, token))

    async def pick(user_id):
        await share.process_pick_callback({"id": "pick", "data": data, "from": {"id": user_id}, "message": {"message_id": 12, "chat": {"id": -51}}})

    if not expired:
        await pick(8)
        # 别人点的只弹窗，不改发起人的候选消息（main #323 起，以前改成「无权限」并清掉按钮）
        assert "无权限" in answers[-1][1] and answers[-1][2:] == (True,)
        assert edits == []
        assert await db.fetchall("SELECT tmdb_id FROM mw_subscriptions") == []
    await pick(7)
    if expired:
        assert "过期" in edits[-1], edits[-1]
        assert await db.fetchall("SELECT tmdb_id FROM mw_subscriptions") == []
    else:
        assert "订阅已受理" in edits[-1], edits[-1]
        rows = await db.fetchall("SELECT tmdb_id,created_by FROM mw_subscriptions")
        assert [tuple(row) for row in rows] == [(44, "tg:7")]
        receipt_edits = list(edits)
        await pick(7)
        # 提交过的选择再点：只回「已处理过」，回执原样留着（main #323 起不再把它改成「已过期或已处理」）
        assert answers[-1][1] == "已处理过，无需再点"
        assert edits == receipt_edits
        assert len(await db.fetchall("SELECT job_id FROM mw_jobs")) == 1


@pytest.mark.asyncio
async def test_account_and_subscription_detail_select_native_directory_for_new_subscriptions(tmp_path, prohibit_mediahelp, monkeypatch):
    from domain.media_workflows.library import CloudEntry
    from integrations.media_workflows.credentials import credential_ref
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from ports import tg_bot_api
    from services.media_workflows.migrations import apply_migrations
    from tests.media_workflows_fake_drive import FakeDrive
    from tests.media_workflows_support import build_test_app
    from tg_bot.common.session_manager import SESSION_MANAGER
    from tg_bot.features import mediahelp, share
    from tg_bot.features.account import handlers as account
    from tg_bot.features.mediahelp import handlers

    drive = FakeDrive()
    path = tmp_path / "native-directory.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    runtime = app.state.media_workflows
    runtime.backend = runtime.settings.MEDIA_SUBSCRIPTION_BACKEND = "native"
    runtime.settings.TG_SESSION_STORE = "memory"
    monkeypatch.setattr("ports.settings_provider._PROVIDER_SINGLETON", lambda: runtime.settings)
    monkeypatch.setattr("forward_bridge.http_client.have_token", prohibit_mediahelp)
    monkeypatch.setattr(handlers, "_start_dir_browser", prohibit_mediahelp)
    monkeypatch.setattr("tg_bot.features.cloud115.persistence.persist_cloud115_dir_async", prohibit_mediahelp)
    panels, answers = [], []

    async def edit(_chat_id, _message_id, text, reply_markup=None):
        panels.append((text, reply_markup))
        return True

    async def ack(_id, text):
        answers.append(text)

    def button(label):
        matches = [item["callback_data"] for row in panels[-1][1]["inline_keyboard"] for item in row if label in item["text"]]
        assert len(matches) == 1, (label, panels[-1])
        assert len(matches[0].encode()) <= 64
        return matches[0]

    async def click(data, *, user_id=7, message_id=12):
        await mediahelp.process_menu_callback(
            {"id": "directory", "data": data, "from": {"id": user_id}, "message": {"message_id": message_id, "chat": {"id": -51}}}
        )

    monkeypatch.setattr(tg_bot_api, "tg_edit_message_kb", edit)
    monkeypatch.setattr(tg_bot_api, "tg_answer_callback", ack)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", edit)
    monkeypatch.setattr(handlers, "tg_answer_callback", ack)
    now = [time.time()]
    monkeypatch.setattr(SESSION_MANAGER, "_now", lambda: now[0])

    async with app.router.lifespan_context(app):
        await account.send_account_panel(-51, 7, edit_message_id=12)
        assert "本地" in panels[-1][0] and "CREDENTIAL_UNAVAILABLE" in panels[-1][0]
        binding = (await runtime.library.confirm_binding(None, "principal", credential_ref("test-cookie"))).binding_id
        for number in range(1, 22):
            drive.add(CloudEntry(binding, str(number), "0", f"Folder {number:02}", True, 0, None, None, None))
        await account.send_account_panel(-51, 7, edit_message_id=12)
        start = button("订阅默认目录")
        await click(start)
        await click(button("下一页"))
        await click(button("上一页"))
        await click(button("下一页"))
        await click(button("Folder 21"))
        assert "Folder 21" in panels[-1][0]
        save = button("选当前目录")
        own_screen = len(panels)
        await click(save, user_id=8)
        assert "权限" in answers[-1] and len(panels) == own_screen
        await click(save, message_id=13)
        assert len(panels) == own_screen
        await click(save)
        assert "已保存" in panels[-1][0]

        receipt = await share.handle_share_link(7, 55, "https://115.com/s/directoryfixture", media_type="movie", picked={"title": "Film"})
        assert "已保存" in receipt.text
        assert (await runtime.db.fetchone("SELECT target_root_id FROM mw_subscriptions WHERE tmdb_id=55"))[0] == "21"
        await handlers.send_sub_menu(-51, 7, edit_message_id=12)
        await click(button("Film"))
        assert "订阅详情" in panels[-1][0]
        detail_picker = button("修改默认目录")
        await click(detail_picker)
        first_folder = button("Folder 01")
        now[0] += 601
        await click(first_folder)
        assert "过期" in answers[-1]
        await click(detail_picker)
        first_folder = button("Folder 01")
        runtime.backend_instance_id = "native:replacement"
        await click(first_folder)
        assert "重新" in answers[-1] and "Folder 01" not in panels[-1][0]
