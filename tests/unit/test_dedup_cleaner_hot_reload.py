from __future__ import annotations

from types import SimpleNamespace

import pytest

from admin import routes_config
from services.dedup.services import cleaner as cleaner_module


@pytest.mark.asyncio
async def test_get_cleaner_rebuilds_after_cloud115_change(monkeypatch: pytest.MonkeyPatch) -> None:
    cleaner_module.reset_cleaner()
    ops_v1 = object()
    ops_v2 = object()
    current = {"ops": ops_v1}

    def fake_bootstrap_module() -> SimpleNamespace:
        return SimpleNamespace(
            create_cleaner_with_client=lambda: cleaner_module.Cleaner(
                cloud115_ops=current["ops"],
            ),
        )

    monkeypatch.setattr(cleaner_module, "_bootstrap_module", fake_bootstrap_module)

    try:
        first = cleaner_module.get_cleaner()
        assert first._cloud115_ops is ops_v1

        current["ops"] = ops_v2
        await routes_config._post_apply_config_hook(app=None, changed_keys=["CLOUD115_COOKIE"])

        second = cleaner_module.get_cleaner()
        assert second is not first
        assert second._cloud115_ops is ops_v2
    finally:
        cleaner_module.reset_cleaner()
