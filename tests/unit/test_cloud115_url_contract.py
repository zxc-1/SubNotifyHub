from __future__ import annotations

import asyncio


def test_fs_flow_uses_configured_cloud115_webapi_and_referer(monkeypatch) -> None:
    from core import cloud115_urls
    from integrations import cloud115_fs_flow
    from settings.urls import URLCategory

    def fake_get_url(category: URLCategory) -> str:
        return {
            URLCategory.CLOUD115_WEBAPI: "https://webapi.mirror.invalid/base",
            URLCategory.CLOUD115_REFERER: "https://cloud115.mirror.invalid/app",
        }[category]

    class _Response:
        status_code = 200

    class _HTTP:
        def __init__(self) -> None:
            self.posts: list[tuple[str, dict]] = []

        async def post(self, url, **kwargs):  # type: ignore[no-untyped-def]
            self.posts.append((url, kwargs))
            return _Response()

        async def get(self, url, **kwargs):  # type: ignore[no-untyped-def]
            raise AssertionError(f"unexpected GET {url}")

    http = _HTTP()
    monkeypatch.setattr(cloud115_urls, "get_url", fake_get_url)

    headers = cloud115_fs_flow._build_fs_headers(type("Client", (), {"cookie_str": "UID=1"})())
    asyncio.run(cloud115_fs_flow._request_post_then_get(http, {"cid": 0}, headers))

    assert headers["Origin"] == "https://cloud115.mirror.invalid"
    assert headers["Referer"] == "https://cloud115.mirror.invalid/app/"
    assert http.posts[0][0] == "https://webapi.mirror.invalid/base/files"


def test_file_ops_use_configured_cloud115_webapi_endpoint(monkeypatch) -> None:
    from core import cloud115_urls
    from integrations import cloud115_file_ops
    from settings.urls import URLCategory

    calls: list[tuple[str, str]] = []

    def fake_get_url(category: URLCategory) -> str:
        assert category is URLCategory.CLOUD115_WEBAPI
        return "https://webapi.mirror.invalid/base"

    async def fake_sdk_request(_client, *, url, action, **_kwargs):  # type: ignore[no-untyped-def]
        calls.append((action, url))
        return {"state": True}

    monkeypatch.setattr(cloud115_urls, "get_url", fake_get_url)
    monkeypatch.setattr(cloud115_file_ops.cloud115_transport, "sdk_request", fake_sdk_request)

    asyncio.run(cloud115_file_ops.move_files(object(), ["1"], 99))
    asyncio.run(cloud115_file_ops.delete_files(object(), ["1"]))

    assert calls == [
        ("move_files", "https://webapi.mirror.invalid/base/files/move"),
        ("delete_to_recycle", "https://webapi.mirror.invalid/base/rb/delete"),
    ]


def test_file_ops_use_configured_cloud115_web_page_endpoint(monkeypatch) -> None:
    from core import cloud115_urls
    from integrations import cloud115_file_ops
    from settings.urls import URLCategory

    calls: list[tuple[str, str]] = []

    def fake_get_url(category: URLCategory) -> str:
        assert category is URLCategory.CLOUD115_WEB
        return "https://cloud115.mirror.invalid/base"

    async def fake_sdk_request(_client, *, url, action, **_kwargs):  # type: ignore[no-untyped-def]
        calls.append((action, url))
        return {"state": True}

    monkeypatch.setattr(cloud115_urls, "get_url", fake_get_url)
    monkeypatch.setattr(cloud115_file_ops.cloud115_transport, "sdk_request", fake_sdk_request)

    asyncio.run(cloud115_file_ops.get_storage_info(object()))
    asyncio.run(cloud115_file_ops.get_offline_space(object()))
    asyncio.run(cloud115_file_ops.get_quota_package_info(object()))

    assert calls == [
        ("storage_info", "https://cloud115.mirror.invalid/base/index.php"),
        ("offline_space", "https://cloud115.mirror.invalid/base/"),
        ("quota_package", "https://cloud115.mirror.invalid/base/web/lixian/"),
    ]


def test_file_ops_reject_blank_file_ids_before_transport(monkeypatch) -> None:
    from integrations import cloud115_file_ops

    calls = []

    async def fake_sdk_request(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        calls.append(_kwargs)
        return {"state": True}

    monkeypatch.setattr(cloud115_file_ops.cloud115_transport, "sdk_request", fake_sdk_request)

    import pytest

    with pytest.raises(cloud115_file_ops.core.ValidationError):
        asyncio.run(cloud115_file_ops.move_files(object(), ["", "   "], 99))

    assert calls == []
