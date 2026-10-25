from __future__ import annotations

from .generic import GenericNativeSourceProvider
from .pan123_wire import Pan123WireClient


class Pan123NativeSourceProvider(GenericNativeSourceProvider):
    provider_id = "pan123"
    historical_provider_id = "123_share"
    display_name = "123 云盘"
    allowed_download_hosts = (".123pan.com", ".123pan.cn", ".123189.com", ".123295.com", ".cjjd18.com", ".cjjd19.com")
    root_endpoint = "https://open-api.123pan.com/api/share/get"
    list_endpoint = "https://open-api.123pan.com/api/share/list"
    resolve_endpoint = "https://open-api.123pan.com/api/file/info"
    download_endpoint = "https://open-api.123pan.com/api/file/download_info"
    requires_account = False
    source_client_class = Pan123WireClient


__all__ = ["Pan123NativeSourceProvider"]
