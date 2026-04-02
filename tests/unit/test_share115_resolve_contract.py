import asyncio
from unittest.mock import patch

import pytest

from core.storage.blob_store import AsyncMemoryKVStore
from integrations.share115 import resolve_best_video_for_share
from integrations.share115.share115_resolve import _RESOLVE_CACHE


@pytest.fixture(autouse=True)
def isolate_caches():
    """Clear all caches and mock kv_store to ensure test isolation."""
    # Clear in-memory cache
    _RESOLVE_CACHE.clear()

    # Mock get_kv_store to return a fresh MemoryKVStore for each test
    # This prevents persistent cache from affecting test results
    mock_kv = AsyncMemoryKVStore()
    with patch("integrations.share115.share115_resolve.get_kv_store_async", return_value=mock_kv):
        yield

    # Clear again after test
    _RESOLVE_CACHE.clear()


class FakeClient:
    def __init__(self, payloads):
        self._payloads = payloads
        self.calls = []

    async def snap(
        self,
        *,
        share_code: str,
        receive_code: str | None = None,
        cid: int = 0,
        offset: int = 0,
        limit: int = 200,
    ):
        self.calls.append((share_code, receive_code, int(cid), offset, limit))
        key = int(cid)
        if key not in self._payloads:
            raise RuntimeError(f"missing payload for cid={cid}")
        return self._payloads[key]


def test_resolve_picks_largest_main_video_in_nested_folder() -> None:
    payload_root = {
        "data": {
            "share_title": "Some.Show.S01",
            "list": [
                {"n": "Season 1", "fid": "100", "is_dir": 1, "s": 0},
                {"n": "readme.txt", "fid": "9", "is_dir": 0, "s": 10},
            ],
        }
    }
    payload_s1 = {
        "data": {
            "list": [
                {"n": "Some.Show.S01E01.mkv", "fid": "201", "is_dir": 0, "s": 1000},
                {"n": "Some.Show.S01E02.mkv", "fid": "202", "is_dir": 0, "s": 2000},
                {"n": "trailer.mp4", "fid": "203", "is_dir": 0, "s": 999999},  # should be de-prioritized
            ]
        }
    }
    c = FakeClient({0: payload_root, 100: payload_s1})

    out = asyncio.run(resolve_best_video_for_share(c, share_code="abcd_contract_1", receive_code="y909", max_depth=3, max_dir_scans=10))
    assert out.get("ok") is True
    assert out.get("filename") == "Some.Show.S01E02.mkv"
    assert out.get("video_count") >= 2
    # Ensure we actually scanned season folder
    assert any(cid == 100 for _sc, _rc, cid, _off, _lim in c.calls)


def test_resolve_falls_back_to_hint_when_no_video_found() -> None:
    payload_root = {
        "data": {
            "share_title": "BluRay.Collection",
            "list": [
                {"n": "BDMV", "fid": "300", "is_dir": 1, "s": 0},
                {"n": "CERTIFICATE", "fid": "301", "is_dir": 1, "s": 0},
            ],
        }
    }
    payload_bdmv = {"data": {"list": [{"n": "STREAM", "fid": "310", "is_dir": 1, "s": 0}]}}
    c = FakeClient({0: payload_root, 300: payload_bdmv, 301: {"data": {"list": []}}, 310: {"data": {"list": []}}})

    out = asyncio.run(resolve_best_video_for_share(c, share_code="abcd_contract_2", receive_code=None, max_depth=2, max_dir_scans=3))
    assert out.get("ok") is True
    assert out.get("fallback") is True
    # filename is used as hint_name when fallback
    assert out.get("filename")
    assert out.get("hint_name")
    assert out.get("video_count") == 0


def test_resolve_single_folder_share_without_is_dir_flag() -> None:
    """Regression: a share root that contains only 1 folder, but payload omits is_dir/fid.

    Historically this would be misclassified as a file and stop BFS, causing TMDB to
    only see the outer folder title. We must detect the folder and descend.
    """
    payload_root = {
        "data": {
            "share_title": "轻年 (2025)",
            "list": [
                # NOTE: no is_dir, no fid; only cid + size==0
                {"n": "轻年 (2025)", "cid": "100", "s": 0},
            ],
        }
    }
    payload_child = {
        "data": {
            "list": [
                {"n": "Forever.Young.S01E01.2025.2160p.WEB-DL.mkv", "fid": "201", "is_dir": 0, "s": 1000},
                {"n": "Forever.Young.S01E02.2025.2160p.WEB-DL.mkv", "fid": "202", "is_dir": 0, "s": 2000},
            ]
        }
    }
    c = FakeClient({0: payload_root, 100: payload_child})
    out = asyncio.run(resolve_best_video_for_share(c, share_code="abcd_contract_3", receive_code="db21", max_depth=3, max_dir_scans=10))
    assert out.get("ok") is True
    assert out.get("filename") == "Forever.Young.S01E02.2025.2160p.WEB-DL.mkv"
    assert any(cid == 100 for _sc, _rc, cid, _off, _lim in c.calls)


def test_share115_exact_name_module_and_state_are_importable() -> None:
    from integrations.share115 import share115_select_flow
    from integrations.share115.share115_select_flow import Share115VideoSelectionState

    assert share115_select_flow is not None
    state = Share115VideoSelectionState(share_title="Demo", reason="fallback")
    assert state.share_title == "Demo"
    assert state.reason == "fallback"


def test_resolve_best_video_for_share_delegates_to_share115_select_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations.share115 import share115_resolve, share115_select_flow

    called = {}

    async def fake_resolve_best_video_for_share(client, **kwargs):
        called["client"] = client
        called["kwargs"] = kwargs
        return {"ok": True, "filename": "Delegated.mkv"}

    monkeypatch.setattr(share115_select_flow, "resolve_best_video_for_share", fake_resolve_best_video_for_share)

    result = asyncio.run(
        share115_resolve.resolve_best_video_for_share(
            object(),
            share_code="abcd_contract_delegate",
            receive_code="rc",
            max_depth=2,
            max_dir_scans=5,
        )
    )

    assert result == {"ok": True, "filename": "Delegated.mkv"}
    assert called["kwargs"]["share_code"] == "abcd_contract_delegate"


def test_share115_private_impl_delegates_to_exact_name_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations.share115 import share115_resolve_helpers, share115_select_flow

    called = {}

    async def fake_resolve_best_video_for_share(client, **kwargs):
        called["client"] = client
        called["kwargs"] = kwargs
        return {"ok": True, "filename": "Delegated.Private.mkv"}

    monkeypatch.setattr(share115_select_flow, "resolve_best_video_for_share", fake_resolve_best_video_for_share)

    client = object()
    result = asyncio.run(
        share115_resolve_helpers._resolve_best_video_for_share_impl(
            client,
            share_code="abcd_contract_private_delegate",
            receive_code="rc2",
            max_depth=4,
            max_dir_scans=6,
        )
    )

    assert result == {"ok": True, "filename": "Delegated.Private.mkv"}
    assert called["client"] is client
    assert called["kwargs"] == {
        "share_code": "abcd_contract_private_delegate",
        "receive_code": "rc2",
        "max_depth": 4,
        "max_dir_scans": 6,
    }
