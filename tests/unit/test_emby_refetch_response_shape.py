from __future__ import annotations

from notifier.service.emby import _handle_emby_refetch_response


class _Resp:
    status_code = 200

    def json(self):
        return ["not", "object"]


def test_handle_emby_refetch_response_rejects_non_object_json_payload() -> None:
    item, reason = _handle_emby_refetch_response(resp=_Resp(), dt_ms=10, url="http://emby.local/Items", stats=None)

    assert item is None
    assert reason == "invalid_shape"
