from __future__ import annotations

import json
from functools import wraps

from services.netdisk_rapid.errors import NetdiskRapidError

try:
    from lz4.block import LZ4BlockError
except ImportError:
    # The SDK also supports built-in or system LZ4, which raises ValueError.
    LZ4BlockError = ValueError


def parse_upload_init_response(response, content: bytes) -> dict:
    from p115cipher import AES_IV, AES_KEY
    from p115cipher.util import aes_cbc_decrypt, lz4_block_decompress

    status = getattr(response, "status_code", getattr(response, "status", 200))
    if status != 200:
        return {"_http_status": status, "status": 0, "state": False, "message": "target upload initialization request failed"}
    try:
        data = memoryview(aes_cbc_decrypt(content, AES_KEY, AES_IV))
        output = bytearray()
        while len(data) >= 2:
            length = int.from_bytes(data[:2], "little")
            if length == 0:
                break
            if length + 2 > len(data):
                raise ValueError("truncated upload response frame")
            output.extend(lz4_block_decompress(data[2 : length + 2], 0x2000))
            data = data[length + 2 :]
        if any(data):
            raise ValueError("invalid upload response padding")
        payload = json.loads(output)
        if not isinstance(payload, dict):
            raise ValueError("upload response must be an object")
        return payload
    except (ValueError, TypeError, IndexError, OverflowError, LZ4BlockError) as exc:
        raise NetdiskRapidError("TARGET_RAPID_RESPONSE_INVALID", "115 upload response could not be decoded") from exc


def bind_upload_response_parser(sdk):
    # The locked SDK overwrites appversion with a rejected placeholder. Keep
    # its signing/encryption and range-proof sequence, with a verified version.
    upload_init = sdk.upload_init

    @wraps(upload_init)
    def parsed_upload_init(payload, base_url="https://uplb.115.com", *, async_=False, **kwargs):
        from p115cipher import make_upload_payload
        from p115client.util import complete_url

        version = "36.2.28"
        form = {"appid": 0, "target": "U_1_0", "sign_key": "", "sign_val": "", "topupload": "true", **payload, "appversion": version}
        if "userid" not in form:
            form["userid"] = sdk.user_id
        if "userkey" not in form:
            form["userkey"] = sdk.user_key
        kwargs["headers"] = {
            **dict(kwargs.get("headers") or ()),
            "content-type": "application/x-www-form-urlencoded",
            "user-agent": f"Mozilla/5.0 115disk/{version} 115Browser/{version} 115wangpan_android/{version}",
        }
        kwargs.update(make_upload_payload(form))
        kwargs.setdefault("parse", parse_upload_init_response)
        return sdk.request(url=complete_url("/4.0/initupload.php", base_url=base_url), method="POST", async_=async_, **kwargs)

    sdk.upload_init = parsed_upload_init
    return sdk
