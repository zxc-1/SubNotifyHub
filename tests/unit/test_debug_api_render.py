from __future__ import annotations

from types import SimpleNamespace

import pytest

from api import debug as debug_api
from core.exceptions.base import ValidationError as AppValidationError


@pytest.mark.asyncio
async def test_debug_render_rejects_non_object_json_without_processing(monkeypatch: pytest.MonkeyPatch) -> None:
    processed: list[object] = []

    async def _process_emby_item(payload):  # type: ignore[no-untyped-def]
        processed.append(payload)
        return None

    class _Request:
        async def json(self):
            return ["not", "object"]

    monkeypatch.setattr(debug_api, "get_settings", lambda: SimpleNamespace(DEBUG_ENABLE_DEBUG_API=True))
    monkeypatch.setattr(debug_api, "process_emby_item", _process_emby_item)

    with pytest.raises(AppValidationError) as exc:
        await debug_api.debug_render(_Request())

    assert exc.value.status_code == 400
    assert exc.value.error_code == debug_api.ErrorCodes.VALIDATION_ERROR
    assert processed == []
