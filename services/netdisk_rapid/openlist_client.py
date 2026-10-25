from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from services.netdisk_rapid.errors import NetdiskRapidError


@dataclass(frozen=True)
class OpenListPage:
    items: tuple[dict[str, object], ...]
    page: int
    per_page: int
    total: int | None = None
    has_more: bool | None = None
    next_cursor: str | None = None

    def __post_init__(self) -> None:
        if self.has_more is None:
            total = self.total if self.total is not None else len(self.items)
            object.__setattr__(self, "has_more", self.page * self.per_page < total)


@dataclass(frozen=True)
class OpenListLink:
    url: str
    headers: dict[str, str]
    expires_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class OpenListStorageView:
    id: int
    driver: str
    mount_path: str
    status: str


class OpenListHttpApiClient:
    """Compatibility name for a retired transport; historical models remain readable."""

    def __init__(self, *, base_url: str, token: str, http_client: Any) -> None:
        del base_url, token, http_client

    async def _retired(self, *_args: Any, **_kwargs: Any) -> None:
        raise NetdiskRapidError("OPENLIST_RETIRED", "OpenList execution is retired; submit a share through Python Rapid")

    get_path_item = list_path = get_link = get_share_item = list_share = _retired
    get_storage_capabilities = list_storages = get_storage = list_driver_names = _retired
    create_storage = delete_storage = _retired
