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
    # Keep SDK payload encryption and upload_file_init's range-proof sequence.
    # Its bundled frame loop indexes past a final single zero padding byte.
    upload_init = sdk.upload_init

    @wraps(upload_init)
    def parsed_upload_init(*args, **kwargs):
        kwargs.setdefault("parse", parse_upload_init_response)
        return upload_init(*args, **kwargs)

    sdk.upload_init = parsed_upload_init
    return sdk
