from __future__ import annotations

import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest
from p115cipher import ecdh_aes_encrypt
from p115client import P115Client

from services.netdisk_rapid import runtime_factory
from services.netdisk_rapid.errors import NetdiskRapidError

pytestmark = pytest.mark.asyncio


def encrypted_response(payload):
    content = json.dumps(payload, separators=(",", ":")).encode()
    for spaces in range(16):
        plain = content + b" " * spaces
        # A literal-only LZ4 block exercises the real SDK decompressor.
        block = bytes([0xF0, len(plain) - 15]) + plain
        frame = len(block).to_bytes(2, "little") + block
        if len(frame) % 16 == 15:
            return ecdh_aes_encrypt(frame + b"\0")
    raise AssertionError("fixture must have one trailing zero byte")


def sdk(monkeypatch, payloads, calls, *, http_status=200):
    client = P115Client("UID=100_A1_1; CID=synthetic; SEID=synthetic")
    client.__dict__["user_id"] = 100
    client.__dict__["user_key"] = "synthetic-user-key"

    def request(url, *, async_, **kwargs):
        calls.append((url, kwargs))

        async def response():
            return kwargs["parse"](SimpleNamespace(status_code=http_status), payloads.pop(0))

        return response()

    client.request = request
    monkeypatch.setattr("integrations.cloud115.client._create_p115_sdk", lambda cookie: client)
    return runtime_factory._build_pan115_sdk_client("UID=synthetic")


async def test_default_115_sdk_decodes_701_with_single_zero_padding(monkeypatch):
    expected = {"status": 7, "statuscode": 701, "sign_key": "synthetic", "sign_check": "1-3"}
    calls = []
    client = sdk(monkeypatch, [encrypted_response(expected)], calls)

    result = await client.upload_init({"filename": "a.bin", "filesize": 6, "fileid": "A" * 40}, async_=True)

    assert result == expected
    assert len(calls) == 1


@pytest.mark.parametrize("app_version", [None, "99.99.99.99"])
async def test_upload_init_uses_server_accepted_app_version(monkeypatch, app_version):
    calls = []
    client = sdk(monkeypatch, [encrypted_response({"status": 7, "statuscode": 701})], calls)
    form = {"filename": "a.bin", "filesize": 6, "fileid": "A" * 40, "target": "U_1_123", "preid": "B" * 40}
    if app_version is not None:
        form["appversion"] = app_version
    original = dict(form)

    await client.upload_init(form, headers={"X-Request-ID": "recorded"}, async_=True)

    assert len(calls) == 1
    assert calls[0][1]["headers"]["user-agent"].startswith("Mozilla/5.0 115disk/36.2.28 ")
    assert calls[0][1]["headers"]["X-Request-ID"] == "recorded"
    payload = upload_form(calls[0][1])
    assert payload["appversion"] == ["36.2.28"]
    assert payload["fileid"] == ["A" * 40]
    assert payload["preid"] == ["B" * 40]
    assert payload["target"] == ["U_1_123"]
    assert payload["sig"] and payload["token"]
    assert form == original


def upload_form(request):
    from p115cipher import AES_IV, AES_KEY
    from p115cipher.util import aes_cbc_decrypt

    return parse_qs(aes_cbc_decrypt(request["data"], AES_KEY, AES_IV).decode("latin-1").rstrip("\0"))


async def test_default_115_sdk_ordinary_init_uses_padding_parser_and_real_range_callback(monkeypatch):
    challenge = {"status": 7, "statuscode": 701, "sign_key": "synthetic", "sign_check": "1-3"}
    complete = {"status": 1, "statuscode": 0, "bucket": "synthetic", "object": "recorded"}
    calls, ranges = [], []
    client = sdk(monkeypatch, [encrypted_response(challenge), encrypted_response(complete)], calls)

    async def read_range(value):
        ranges.append(value)
        return b"bcd"

    result = await client.upload_file_init("a.bin", 6, "A" * 40, read_range, pid="123", async_=True)

    assert result["status"] == 1 and result["reuse"] is False
    assert ranges == ["1-3"]
    assert len(calls) == 2
    assert all(upload_form(call[1])["appversion"] == ["36.2.28"] for call in calls)
    assert upload_form(calls[1][1])["sign_key"] == ["synthetic"]
    assert upload_form(calls[1][1])["sign_val"] == ["924F61661A3472DA74307A35F2C8D22E07E84A4D"]


async def test_default_115_sdk_invalid_frame_reports_error_without_replaying(monkeypatch):
    calls = []
    client = sdk(monkeypatch, [ecdh_aes_encrypt(b"\x20\x00invalid" + b"\0" * 7)], calls)

    with pytest.raises(NetdiskRapidError) as error:
        await client.upload_init({"filename": "a.bin", "filesize": 6, "fileid": "A" * 40}, async_=True)

    assert error.value.code == "TARGET_RAPID_RESPONSE_INVALID"
    assert len(calls) == 1


@pytest.mark.parametrize("status", [401, 429, 502])
async def test_upload_response_http_errors_are_classified_before_decryption(status):
    from services.netdisk_rapid.targets.pan115_sdk_response import parse_upload_init_response

    result = parse_upload_init_response(SimpleNamespace(status_code=status), b"not encrypted")

    assert result["_http_status"] == status


async def test_upload_response_rejects_nonzero_trailing_data():
    from services.netdisk_rapid.targets.pan115_sdk_response import parse_upload_init_response

    with pytest.raises(NetdiskRapidError, match="TARGET_RAPID_RESPONSE_INVALID"):
        parse_upload_init_response(SimpleNamespace(status_code=200), ecdh_aes_encrypt(b"\0\0unexpected" + b"\0" * 4))


@pytest.mark.parametrize("status", [401, 429, 502])
async def test_ordinary_sdk_init_http_error_remains_a_rejected_response(monkeypatch, status):
    calls = []
    client = sdk(monkeypatch, [b"not encrypted"], calls, http_status=status)

    result = await client.upload_file_init("a.bin", 6, "A" * 40, pid="123", async_=True)

    assert result["_http_status"] == status
    assert result["state"] is False and result["reuse"] is False
    assert len(calls) == 1
