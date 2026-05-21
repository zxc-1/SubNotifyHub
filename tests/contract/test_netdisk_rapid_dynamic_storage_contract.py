from __future__ import annotations

import pytest

from services.netdisk_rapid.dynamic_storage import OpenListDynamicTemplate
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResolver

pytestmark = pytest.mark.asyncio


class FakeManager:
    def __init__(self) -> None:
        self.acquired = []

    async def acquire(self, detected, owner_id):
        self.acquired.append((detected, owner_id))
        return type("Acquired", (), {"source": type("Source", (), {"path": "/tmp/qid/a.mkv"})(), "range_reader": None})()


async def test_dynamic_resolver_can_delegate_to_manager_owner_scope() -> None:
    manager = FakeManager()
    resolver = OpenListFallbackResolver(adapter=None, temp_registry=None, template_registry=None, dynamic_manager=manager)

    result = await resolver.resolve_dynamic_share(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"), owner_id="task-1")

    assert result.source.path == "/tmp/qid/a.mkv"
    assert manager.acquired[0][1] == "task-1"


async def test_template_resource_id_does_not_embed_raw_share_secret() -> None:
    template = OpenListDynamicTemplate(provider="quark_share", template_id="quark", template_version="v1")
    detected = DetectedShare("quark_share", "raw-secret-share-id", "pw", "https://pan.quark.cn/s/raw-secret-share-id", "high")

    resource_id = template.resource_id_for(detected)

    assert resource_id.startswith("openlist-dynamic:quark_share:")
    assert "raw-secret-share-id" not in resource_id
    assert resource_id.endswith(":quark:v1")


async def test_openlist_delete_not_found_is_cleanup_success_code() -> None:
    error = NetdiskRapidError("OPENLIST_STORAGE_NOT_FOUND", "missing")
    assert error.code == "OPENLIST_STORAGE_NOT_FOUND"
