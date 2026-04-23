from __future__ import annotations

from pathlib import Path

import tg_bot.app.dispatcher as dispatcher_module

MODULE_PATH = Path(dispatcher_module.__file__)


def test_dispatcher_no_longer_keeps_live_session_manager_offline_helper() -> None:
    assert not hasattr(dispatcher_module, "_run_cloud115_offline_submit")


def test_dispatcher_source_does_not_keep_static_session_manager_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "dispatcher_deps" not in source
    assert "from tg_bot.common.session_manager import SESSION_MANAGER" not in source
    assert "from tg_bot.storage import get_lixian_dir_pick_mode, init_db" not in source
