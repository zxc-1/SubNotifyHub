"""Unit-test session setup.

Many unit tests exec a real source file inside a fake package tree (``ModuleType`` with
``__path__ = []``). Those packages cannot load submodules from disk, so a real sibling that
the code imports (``from .availability import ...``, ``from tg_bot.common.outmsg import ...``)
only resolves when an earlier test already put the real module in ``sys.modules``. In the full
suite that happens by accident; running one file alone failed with ModuleNotFoundError.

Import those real, side-effect-free leaf modules once up front so a single test file behaves
the same as it does inside the full suite. Tests that need a fake still override these entries
through ``monkeypatch.setitem(sys.modules, ...)``.

Only add modules whose import does no I/O. ``tg_bot.features.cloud115.extract`` is deliberately
absent: importing it loads the whole cloud115 package and p115client (creates a cache dir and
spawns a subprocess), so the tests that need it fake it in their own stub tree instead.
"""

from __future__ import annotations

import core.bool_flags  # noqa: F401
import services.dedup.models.index  # noqa: F401
import tg_bot.app.feature_flags  # noqa: F401
import tg_bot.callbacks.prefixes  # noqa: F401
import tg_bot.common.callback_guard  # noqa: F401
import tg_bot.common.outmsg  # noqa: F401
import tg_bot.common.settings_flags  # noqa: F401
import tg_bot.features.hotlist.availability  # noqa: F401
import tg_bot.infra.telegram_retry_ops  # noqa: F401
