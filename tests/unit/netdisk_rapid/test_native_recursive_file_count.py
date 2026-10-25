from __future__ import annotations

import pytest

from services.netdisk_rapid.models import DetectedShare
from services.netdisk_rapid.native.models import SourceLocator
from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider

pytestmark = pytest.mark.asyncio


async def test_recursive_expansion_has_the_same_file_count_as_preview():
    class Client:
        async def list_share(self, *, parent_ref, **kwargs):
            if parent_ref == "0":
                return {"items": [{"id": "folder", "name": "folder", "is_dir": True, "size": 0}, {"id": "a", "name": "a.txt", "size": 4}]}
            return {"items": [{"id": "b", "name": "b.txt", "size": 5}]}

    provider = AliyunNativeSourceProvider(client=Client())
    share = DetectedShare(provider="aliyun_share", share_id="synthetic", password=None, raw_url="https://www.alipan.com/s/synthetic", confidence=1)
    preview = await provider.preview_selection(share, entry_refs=["folder", "a"], recursive=True, access_secret=None)
    page = await provider.expand_selection(SourceLocator("aliyun", "synthetic", "0", "/"), cursor=None, page_size=100, access_secret=None)

    assert len(page.entries) == preview.file_count == 2
    assert all(not entry.is_dir for entry in page.entries)


@pytest.mark.parametrize("provider_id", ["quark", "uc"])
async def test_quark_uc_recursive_expansion_counts_files_only(provider_id):
    from services.netdisk_rapid.native.providers.quark_uc import QuarkNativeSourceProvider, UcNativeSourceProvider
    from services.netdisk_rapid.quark_share_client import QuarkShareEntry, QuarkShareSession

    class Client:
        async def open_share(self, share_id, password, cookie):
            return QuarkShareSession(share_id, "stoken")

        async def list_entries(self, session, parent, cookie):
            if parent == "0":
                return (QuarkShareEntry("folder", "0", "folder", 0, True, "dir-token"), QuarkShareEntry("a", "0", "a.txt", 4, False, "a-token"))
            return (QuarkShareEntry("b", "folder", "b.txt", 5, False, "b-token"),)

    cls = QuarkNativeSourceProvider if provider_id == "quark" else UcNativeSourceProvider
    provider = cls(client=Client(), cookie="synthetic")
    page = await provider.expand_selection(SourceLocator(provider_id, "synthetic", "0", "/"), cursor=None, page_size=100, access_secret=None)
    assert len(page.entries) == 2
    assert all(not entry.is_dir for entry in page.entries)
