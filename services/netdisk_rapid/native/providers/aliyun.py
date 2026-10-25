from __future__ import annotations

from .aliyun_saved_share import AliyunSavedShareProvider
from .aliyun_wire import AliyunWireClient


class AliyunNativeSourceProvider(AliyunSavedShareProvider):
    provider_id = "aliyun"
    historical_provider_id = "aliyun_share"
    display_name = "阿里云盘"
    allowed_download_hosts = (".aliyundrive.com", ".aliyundrive.net", ".alipan.com")
    root_endpoint = "https://api.aliyundrive.com/adrive/v3/share_link/get_share_by_anonymous"
    list_endpoint = "https://api.aliyundrive.com/adrive/v2/file/list"
    resolve_endpoint = "https://api.aliyundrive.com/adrive/v2/file/get"
    download_endpoint = "https://api.aliyundrive.com/adrive/v2/file/get_download_url"
    source_client_class = AliyunWireClient


__all__ = ["AliyunNativeSourceProvider"]
