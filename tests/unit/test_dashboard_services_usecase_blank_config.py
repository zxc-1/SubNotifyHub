from __future__ import annotations

import asyncio
import types

from ports.settings_provider import set_settings_provider
from services.dashboard.usecases import get_dashboard_usecase


class _BlankSettings:
    EMBY_BASE_URL = "   "
    EMBY_API_KEY = "\t"
    TG_BOT_TOKEN = " "
    CLOUD115_COOKIE = ""
    MEDIAHELP_BASE = "   "
    MEDIAHELP_BASE_URL = ""
    TG_BOT_MODE = "polling"


def test_dashboard_services_treats_blank_config_values_as_unconfigured() -> None:
    set_settings_provider(lambda: _BlankSettings())

    app = types.SimpleNamespace(state=types.SimpleNamespace(dashboard_health=None))
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    result = asyncio.run(uc.get_services(app=app, refresh=False, trace_id="blank"))
    payload = result["payload"]

    assert payload["emby"]["status"] == "offline"
    assert payload["telegram"]["status"] == "offline"
    assert payload["cloud115"]["status"] == "offline"
    assert payload["mediahelp"]["status"] == "offline"
