from __future__ import annotations

from services.netdisk_rapid.login.aliyun import AliyunQrLogin
from services.netdisk_rapid.login.baidu import BaiduQrLogin
from services.netdisk_rapid.login.base import LoginAdapter
from services.netdisk_rapid.login.cloud189 import Cloud189QrLogin
from services.netdisk_rapid.login.guangya import GuangyaQrLogin
from services.netdisk_rapid.login.pan123 import Pan123QrLogin
from services.netdisk_rapid.login.quark_uc import QuarkQrLogin, UcQrLogin


def default_login_adapters() -> list[LoginAdapter]:
    """Official-endpoint QR login adapters available to the runtime.

    Thunder and PikPak are intentionally absent: their share reads require
    device-bound captcha signing material that a scan login cannot supply.
    """

    return [QuarkQrLogin(), UcQrLogin(), BaiduQrLogin(), Pan123QrLogin(), Cloud189QrLogin(), AliyunQrLogin(), GuangyaQrLogin()]


__all__ = ["default_login_adapters"]
