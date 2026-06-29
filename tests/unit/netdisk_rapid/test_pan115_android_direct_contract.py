import json

import pytest

from services.netdisk_rapid.source_readers.pan115_android_direct import Pan115AndroidDirectClient


@pytest.mark.asyncio
async def test_android_direct_client_posts_pickcode_and_decrypts_url():
    calls = []

    class HttpClient:
        async def post(self, url, data, headers):
            calls.append((url, data, headers))
            return type(
                "Response",
                (),
                {
                    "status_code": 200,
                    "json": lambda self: {"data": "encrypted-response"},
                    "raise_for_status": lambda self: None,
                },
            )()

    client = Pan115AndroidDirectClient(
        http_client=HttpClient(),
        encrypt=lambda plain: "encrypted-" + plain.decode(),
        decrypt=lambda encrypted: json.dumps({"url": "https://cdn.example.test/file"}).encode(),
    )

    url = await client.get_download_url_by_pickcode("pick-1", cookie="UID=redacted")

    assert url == "https://cdn.example.test/file"
    assert calls[0][0] == "https://proapi.115.com/android/2.0/ufile/download"
    assert "pick-1" in calls[0][1]["data"]
    assert calls[0][2]["Cookie"] == "UID=redacted"
