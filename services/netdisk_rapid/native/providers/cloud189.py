from __future__ import annotations

from .cloud189_wire import Cloud189WireClient
from .managed import CheckpointedTemporaryShareProvider


class Cloud189NativeSourceProvider(CheckpointedTemporaryShareProvider):
    direct_download_first = True
    requires_account = False
    provider_id = "cloud189"
    historical_provider_id = "189_share"
    display_name = "天翼云盘"
    allowed_download_hosts = (".189.cn", ".cloud189.cn", ".ctyunapi.cn", ".ctyunxs.cn")
    root_endpoint = "https://cloud.189.cn/api/open/share/getShareInfo.action"
    list_endpoint = "https://cloud.189.cn/api/open/share/getShareFileList.action"
    resolve_endpoint = "https://cloud.189.cn/api/open/file/getFileInfo.action"
    download_endpoint = "https://cloud.189.cn/api/open/file/getFileDownloadUrl.action"
    source_client_class = Cloud189WireClient


__all__ = ["Cloud189NativeSourceProvider"]
