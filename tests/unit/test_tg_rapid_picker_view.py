from __future__ import annotations

from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing
from tg_bot.features.rapid import pick_jobs
from tg_bot.features.rapid.views import build_picker_keyboard, build_picker_text


def setup_function() -> None:
    pick_jobs.reset_pick_jobs()


def _listing(entries: list[RapidShareEntry]) -> RapidShareListing:
    return RapidShareListing(entries=tuple(entries), total=len(entries))


def _mixed_listing() -> RapidShareListing:
    return _listing(
        [
            RapidShareEntry(name="a.mkv", size=100, is_dir=False, ref="fa"),
            RapidShareEntry(name="b.mkv", size=200, is_dir=False, ref="fb"),
            RapidShareEntry(name="season1", size=0, is_dir=True, ref="ds"),
        ]
    )


def test_picker_text_lists_files_and_dirs_with_selection_marks() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.toggle_selection(token, "fa")
    job = pick_jobs.get_pick_job(token)

    text = build_picker_text(job, _mixed_listing(), page_size=8)

    assert "a.mkv" in text
    assert "season1" in text
    # 已勾选文件有勾选标记，未勾选没有
    assert "✅" in text or "☑" in text


def test_picker_keyboard_has_toggle_dir_and_submit_buttons() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.toggle_selection(token, "fa")
    job = pick_jobs.get_pick_job(token)

    kb = build_picker_keyboard(job, _mixed_listing(), page_size=8)
    buttons = [btn["callback_data"] for row in kb["inline_keyboard"] for btn in row]

    # 文件 toggle、目录整传/进入、提交、取消
    assert any(f"pick:{token}:0" in cb for cb in buttons)  # 第一个文件 toggle
    assert any(f"dall:{token}:2" in cb for cb in buttons)  # 目录整传（索引2）
    assert any(f"din:{token}:2" in cb for cb in buttons)  # 目录进入
    assert any(f"go:{token}" in cb for cb in buttons)  # 提交选中
    assert any(f"pcancel:{token}" in cb for cb in buttons)  # 取消


def test_picker_dir_name_button_enters_not_whole_transfers() -> None:
    # UX 防误伤：点目录「名字」应进入目录（din），不能触发整目录秒传（dall）——
    # 整传只由显式「整传」按钮触发。
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    job = pick_jobs.get_pick_job(token)

    kb = build_picker_keyboard(job, _mixed_listing(), page_size=8)
    dir_row = next(row for row in kb["inline_keyboard"] if any("season1" in btn["text"] for btn in row))
    name_btn = next(btn for btn in dir_row if "season1" in btn["text"])
    all_btn = next(btn for btn in dir_row if btn["text"] == "整传")

    assert name_btn["callback_data"] == f"{_rapid_prefix()}din:{token}:2"
    assert all_btn["callback_data"] == f"{_rapid_prefix()}dall:{token}:2"


def _rapid_prefix() -> str:
    from importlib import import_module

    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)


def test_picker_keyboard_paginates_when_over_page_size() -> None:
    entries = [RapidShareEntry(name=f"f{i}.mkv", size=i, is_dir=False, ref=f"r{i}") for i in range(20)]
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    job = pick_jobs.get_pick_job(token)

    kb = build_picker_keyboard(job, _listing(entries), page_size=8)
    buttons = [btn["callback_data"] for row in kb["inline_keyboard"] for btn in row]

    # 首页应有下一页按钮，无上一页
    assert any(f"ppage:{token}:1" in cb for cb in buttons)
    assert not any(f"ppage:{token}:-1" in cb for cb in buttons)


def test_picker_submit_button_shows_selected_count() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.toggle_selection(token, "fa")
    pick_jobs.toggle_selection(token, "fb")
    job = pick_jobs.get_pick_job(token)

    kb = build_picker_keyboard(job, _mixed_listing(), page_size=8)
    texts = [btn["text"] for row in kb["inline_keyboard"] for btn in row]

    assert any("2" in t and ("秒传" in t or "提交" in t) for t in texts)
