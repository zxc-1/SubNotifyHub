"""Shared stub for tests that exec ``tg_bot/features/cloud115/__init__.py`` in a fake package tree.

The package eagerly imports ``extract`` / ``offline_file_confirm`` / ``persistence``. With a fake
``__path__ = []`` package those can't load from disk, so these tests only passed when an earlier
test had already imported the real cloud115 package. Faking them keeps each test file runnable
on its own; the real modules are not preloaded because importing them pulls in p115client
(creates a cache dir and spawns a subprocess).
"""

from __future__ import annotations

import sys
from types import ModuleType


def _unused(*_args, **_kwargs):
    raise AssertionError("cloud115 eager sibling fake should not be called by this test")


def install_cloud115_eager_sibling_fakes(monkeypatch) -> None:
    extract = ModuleType("tg_bot.features.cloud115.extract")
    extract._decode_wrapped_link = _unused
    extract._extract_cloud115_offline_urls = _unused
    extract.extract_cloud115_offline_urls = _unused

    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm._process_115file_callback = _unused

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._persist_cloud115_cookie = _unused
    persistence._persist_cloud115_dir = _unused

    for module in (extract, offline_file_confirm, persistence):
        monkeypatch.setitem(sys.modules, module.__name__, module)
