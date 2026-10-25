from __future__ import annotations

from .generic import GenericNativeSourceProvider
from .pikpak_wire import PikPakWireClient


class PikPakNativeSourceProvider(GenericNativeSourceProvider):
    provider_id = "pikpak"
    historical_provider_id = "pikpak_share"
    display_name = "PikPak"
    allowed_download_hosts = (".mypikpak.com", ".pikpak.com", ".cf-pikpak.com")
    root_endpoint = PikPakWireClient.share_url
    list_endpoint = PikPakWireClient.detail_url
    resolve_endpoint = PikPakWireClient.file_info_url
    download_endpoint = PikPakWireClient.file_info_url
    source_client_class = PikPakWireClient


__all__ = ["PikPakNativeSourceProvider"]
