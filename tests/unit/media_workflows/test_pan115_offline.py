import base64

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.pan115_offline import Pan115OfflineAdapter

_ED2K_DIGEST = "abcdef0123456789" * 2
_AMBIGUOUS = "abcdef23" * 4
_BTIH = base64.b32decode(_AMBIGUOUS.upper()).hex()
_AICH = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def ed2k(digest, *, extension=""):
    return {"url": f"ed2k://|file|Fixture.mp4|312387|{digest.upper()}|{extension}/", "info_hash": digest, "status": 2, "wp_path_id": "0"}


class ListDrive:
    def __init__(self, *pages):
        self.pages = pages
        self.pages_seen = []

    async def offline_page(self, binding, page):
        self.pages_seen.append((binding, page))
        return {"page": page, "page_count": len(self.pages), "tasks": self.pages[page - 1]}


def remote(drive):
    return Pan115OfflineAdapter(drive, None, None, None, None, None)


def test_btih_converts_base32_to_same_hex_and_rejects_v2():
    from integrations.media_workflows.pan115_offline import normalize_infohash

    raw = b"01234567890123456789"
    assert normalize_infohash(raw.hex().upper()) == normalize_infohash(base64.b32encode(raw).decode()) == raw.hex()
    with pytest.raises(MediaWorkflowError) as error:
        normalize_infohash("urn:btmh:1220" + "0" * 64)
    assert error.value.code == "MAGNET_UNSUPPORTED"


def test_list_filter_stat_is_not_a_task_completion_status():
    from integrations.media_workflows.pan115_offline import task_state

    assert task_state({"stat": 11}) == "unrecognized"
    assert task_state({"stat": 12, "status": 2}) == "complete"
    assert task_state({"stat": 11, "status": 1}) == "running"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("other_digest", "existing", "extension"),
    [(_ED2K_DIGEST, True, ""), (_AMBIGUOUS, False, ""), (_AMBIGUOUS, True, ""), (_AMBIGUOUS, False, f"h={_AICH}|"), (_ED2K_DIGEST, True, f"h={_AICH}|")],
)
async def test_find_remote_distinguishes_ed2k_file_hashes_in_mixed_pages(other_digest, existing, extension):
    expected = {"url": f"magnet:?xt=urn:btih:{_BTIH}", "info_hash": _AMBIGUOUS, "status": 1, "wp_path_id": "9"}
    drive = ListDrive([ed2k(other_digest, extension=extension)], [expected] if existing else [{"info_hash": "b" * 40}])
    assert await remote(drive)._find_remote("binding", _BTIH) == (expected if existing else None)
    assert drive.pages_seen == [("binding", 1), ("binding", 2)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unproven",
    [
        {"info_hash": _AMBIGUOUS},
        {"info_hash": _ED2K_DIGEST, "url": "ed2k://|file|Fixture.mp4|312387|not-a-hash|/"},
        ed2k(_AMBIGUOUS) | {"info_hash": "a" * 40},
        ed2k(_AMBIGUOUS) | {"info_hash": "b" * 32},
        ed2k(_AMBIGUOUS) | {"url": "ed2k://|server|example.invalid|4242|/"},
        ed2k(_AMBIGUOUS, extension="h=" + "0" * 32 + "|"),
        ed2k(_AMBIGUOUS, extension=f"h={_AICH[:-1]}|"),
        ed2k(_AMBIGUOUS, extension=f"h={_AICH}|h={_AICH}|"),
        ed2k(_AMBIGUOUS, extension=f"p={_AICH}|"),
        ed2k(_AMBIGUOUS, extension=f"h={_AICH}"),
        ed2k(_AMBIGUOUS, extension=f"h={_AICH}|") | {"info_hash": "b" * 32},
        ed2k(_AMBIGUOUS) | {"url": f"ed2k://|file|Fixture.mp4|bad-size|{_AMBIGUOUS}|/"},
        {"url": f"ed2k://|file|Fixture.mp4|312387|{_AMBIGUOUS}|/"},
        {"url": "https://example.invalid/fixture", "info_hash": "a" * 40},
        {"url": f"magnet:?xt=urn:btih:{_BTIH}"},
        {"url": "magnet:?xt=urn:btmh:1220" + "0" * 64, "info_hash": _BTIH},
        {"url": f"magnet:?xt=urn:btih:{'a' * 40}", "info_hash": _BTIH},
        {"url": f"magnet:?xt=urn:btih:{_BTIH}&xt=urn:btih:{'a' * 40}", "info_hash": _BTIH},
        {"url": f"magnet:?xt=urn:btih:{_BTIH}", "info_hash": _BTIH, "infohash": "a" * 40},
    ],
)
async def test_find_remote_rejects_missing_conflicting_or_unknown_task_identity(unproven):
    drive = ListDrive([{"info_hash": _BTIH}], [unproven])
    with pytest.raises(MediaWorkflowError) as error:
        await remote(drive)._find_remote("binding", _BTIH)
    assert error.value.code == "OFFLINE_LIST_INCOMPLETE"
    assert drive.pages_seen == [("binding", 1), ("binding", 2)]


@pytest.mark.asyncio
async def test_find_remote_refuses_multiple_matching_magnets_across_pages():
    legacy = {"info_hash": _BTIH}
    explicit = {"url": f"magnet:?xt=urn:btih:{_AMBIGUOUS.upper()}", "infohash": _BTIH}
    drive = ListDrive([ed2k(_AMBIGUOUS), legacy], [explicit])
    with pytest.raises(MediaWorkflowError) as error:
        await remote(drive)._find_remote("binding", _BTIH)
    assert error.value.code == "OPERATION_OUTCOME_UNKNOWN"
