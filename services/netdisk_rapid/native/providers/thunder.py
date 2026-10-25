from __future__ import annotations

from .managed import CheckpointedTemporaryShareProvider
from .thunder_wire import ThunderWireClient


class ThunderNativeSourceProvider(CheckpointedTemporaryShareProvider):
    provider_id = "thunder"
    historical_provider_id = "thunder_share"
    display_name = "迅雷网盘"
    allowed_download_hosts = (".xunlei.com", ".xlpan.com")
    root_endpoint = "https://x-api-pan.xunlei.com/drive/v1/share"
    list_endpoint = "https://x-api-pan.xunlei.com/drive/v1/share/detail"
    resolve_endpoint = "https://x-api-pan.xunlei.com/drive/v1/share/detail"
    download_endpoint = "https://x-api-pan.xunlei.com/drive/v1/files/{file_id}"
    source_client_class = ThunderWireClient


__all__ = ["ThunderNativeSourceProvider"]
