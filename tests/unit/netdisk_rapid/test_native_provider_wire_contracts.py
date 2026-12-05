from __future__ import annotations

import base64

import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare
from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
from services.netdisk_rapid.native.providers.aliyun_wire import AliyunWireClient
from services.netdisk_rapid.native.providers.pan123 import Pan123NativeSourceProvider
from services.netdisk_rapid.native.providers.pikpak import PikPakNativeSourceProvider
from services.netdisk_rapid.native.providers.pikpak_wire import PikPakWireClient

pytestmark = pytest.mark.asyncio


class Response:
    def __init__(self, payload: object, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.headers: dict[str, str] = {}

    def json(self) -> object:
        return self.payload


class RecordingTransport:
    def __init__(self, responses: list[Response]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, object]]] = []

    async def get(self, url: str, **kwargs: object) -> Response:
        self.calls.append(("GET", url, kwargs))
        return self.responses.pop(0)

    async def post(self, url: str, **kwargs: object) -> Response:
        self.calls.append(("POST", url, kwargs))
        return self.responses.pop(0)


class _Lease:
    def __init__(self, credential: CredentialPayload, *, account_id: str, credential_revision: int) -> None:
        self.credential = credential
        self.account_id = account_id
        self.credential_revision = credential_revision

    async def __aenter__(self) -> CredentialPayload:
        return self.credential

    async def __aexit__(self, *args: object) -> None:
        return None


class _CredentialResolver:
    def __init__(self, credential: CredentialPayload) -> None:
        self.credential = credential
        self.account_id = "account-1"
        self.credential_revision = 1

    def get_default_credential(self, provider_id: str, *, capability: str) -> _Lease:
        del provider_id, capability
        return _Lease(
            self.credential,
            account_id=self.account_id,
            credential_revision=self.credential_revision,
        )

    async def update_credential(
        self,
        account_id: str,
        expected_revision: int,
        credential: CredentialPayload,
    ) -> None:
        assert account_id == self.account_id
        assert expected_revision == self.credential_revision
        self.credential = credential
        self.credential_revision += 1


def _credential_resolver(credential: CredentialPayload) -> _CredentialResolver:
    return _CredentialResolver(credential)


def _share(provider: str) -> DetectedShare:
    return DetectedShare(provider, "share-1", "pw-1", f"https://sandbox.invalid/{provider}/share-1", "high")


async def test_aliyun_uses_refresh_exchange_share_token_and_share_list_contract() -> None:
    transport = RecordingTransport(
        [
            Response({"access_token": "access-1", "refresh_token": "refresh-2", "expires_in": 3600}),
            Response({"share_token": "share-token-1", "expires_in": 600}),
            Response(
                {
                    "items": [{"file_id": "f-1", "name": "movie.mkv", "type": "file", "size": 4, "drive_id": "drive-1"}],
                    "next_marker": "",
                }
            ),
        ]
    )
    provider = AliyunNativeSourceProvider(
        http_client=transport,
        credential_resolver=_credential_resolver(CredentialPayload(values={"refresh_token": "refresh-1"})),
    )

    listing = await provider.list_share(
        _share("aliyun_share"),
        parent_ref=None,
        access_secret=ShareAccessSecret(password="pw-1"),
    )

    assert [entry.ref for entry in listing.entries] == ["f-1"]
    assert [(method, url) for method, url, _ in transport.calls] == [
        ("POST", "https://auth.alipan.com/v2/account/token"),
        ("POST", "https://api.alipan.com/v2/share_link/get_share_token"),
        ("POST", "https://api.alipan.com/adrive/v3/file/list"),
    ]
    token_body = transport.calls[0][2]["json"]
    assert token_body == {"grant_type": "refresh_token", "refresh_token": "refresh-1"}
    share_body = transport.calls[1][2]["json"]
    assert share_body == {"share_id": "share-1", "share_pwd": "pw-1"}
    list_call = transport.calls[2][2]
    assert list_call["json"] == {
        "image_thumbnail_process": "image/resize,w_160/format,jpeg",
        "image_url_process": "image/resize,w_1920/format,jpeg",
        "limit": 200,
        "order_by": "name",
        "order_direction": "ASC",
        "parent_file_id": "root",
        "share_id": "share-1",
        "video_thumbnail_process": "video/snapshot,t_1000,f_jpg,ar_auto,w_300",
        "marker": "",
    }
    assert list_call["headers"]["x-share-token"] == "share-token-1"
    assert list_call["headers"]["X-Canary"] == "client=web,app=share,version=v2.3.1"


@pytest.mark.parametrize(
    ("status", "payload", "error_code"),
    [
        (400, {"code": "InvalidParameter.RefreshToken", "message": "private-response-detail"}, "NATIVE_AUTH_REQUIRED"),
        (400, {"code": "InvalidParameter.Other"}, "NATIVE_PROVIDER_UNAVAILABLE"),
        (400, {"access_token": "untrusted-on-error"}, "NATIVE_PROVIDER_UNAVAILABLE"),
        (400, [], "NATIVE_PROVIDER_UNAVAILABLE"),
        (429, {"code": "InvalidParameter.RefreshToken"}, "NATIVE_PROVIDER_RATE_LIMITED"),
        (503, {"code": "InvalidParameter.RefreshToken"}, "NATIVE_PROVIDER_UPSTREAM_FAILED"),
    ],
)
async def test_aliyun_rejected_refresh_stops_before_share_access(status, payload, error_code) -> None:
    transport = RecordingTransport([Response(payload, status)])
    credential = CredentialPayload({"refresh_token": "synthetic-old-refresh", "access_token": "synthetic-old-access"})
    resolver = _credential_resolver(credential)
    provider = AliyunNativeSourceProvider(http_client=transport, credential_resolver=resolver)

    with pytest.raises(NetdiskRapidError) as error:
        await provider.list_share(_share("aliyun_share"), parent_ref=None, access_secret=None)

    assert error.value.code == error_code
    assert [(method, url) for method, url, _ in transport.calls] == [("POST", AliyunWireClient.auth_url)]
    assert resolver.credential_revision == 1 and resolver.credential == credential
    assert "private-response-detail" not in str(error.value)


async def test_123_share_uses_signed_list_public_download_and_decodes_download_params() -> None:
    encoded = base64.b64encode(b"https://download.123pan.com/object/file").decode()
    transport = RecordingTransport(
        [
            Response(
                {
                    "code": 0,
                    "data": {"InfoList": [{"FileName": "movie.mkv", "FileId": 12, "Type": 0, "Size": 4, "Etag": "etag", "S3KeyFlag": "flag"}], "Next": "-1"},
                }
            ),
            Response({"code": 0, "data": {"DownloadURL": f"https://download.123pan.com/redirect?params={encoded}"}}),
            Response({"data": {"redirect_url": "https://cdn.123189.com/original/movie.mkv"}}),
        ]
    )
    provider = Pan123NativeSourceProvider(http_client=transport)
    share = _share("123_share")

    listing = await provider.list_share(share, parent_ref=None, access_secret=ShareAccessSecret(password="pw-1"))
    assert listing.entries[0].ref == "12"
    result = await (await provider._client()).get_download_url(
        source={"share_id": "share-1", "entry_ref": "12", "name": "movie.mkv", "etag": "etag", "s3key_flag": "flag", "size": 4},
        password="pw-1",
        credential=None,
    )

    method, url, kwargs = transport.calls[0]
    assert method == "GET"
    assert url == "https://yun.123pan.com/b/api/share/get"
    params = kwargs["params"]
    assert params["shareKey"] == "share-1"
    assert params["SharePwd"] == "pw-1"
    assert params["parentFileId"] == "0"
    assert params["Page"] == "1"
    assert any(str(key).isdigit() for key in params)
    assert transport.calls[1][0:2] == ("POST", "https://www.123pan.cn/b/api/share/download/info")
    assert transport.calls[1][2]["json"] == {
        "shareKey": "share-1",
        "SharePwd": "pw-1",
        "etag": "etag",
        "fileId": "12",
        "s3keyFlag": "flag",
        "size": 4,
        "driveId": "0",
        "FileName": "movie.mkv",
    }
    download_headers = transport.calls[1][2]["headers"]
    assert download_headers["platform"] == "android"
    assert download_headers["app-version"] == "43"
    assert download_headers["Origin"] == "https://www.123pan.cn"
    assert "Authorization" not in download_headers and "Cookie" not in download_headers
    assert transport.calls[1][2]["params"] == {}
    assert transport.calls[2][0:2] == ("GET", "https://download.123pan.com/object/file")
    assert transport.calls[2][2] == {"headers": {"Referer": "https://yun.123pan.com/"}, "follow_redirects": False}
    assert len(transport.calls) == 3
    assert result["url"] == "https://cdn.123189.com/original/movie.mkv"
    assert result["headers"] == {"Referer": "https://download.123pan.com/"}


async def test_pikpak_share_uses_get_detail_page_token_and_file_info_contract() -> None:
    transport = RecordingTransport(
        [
            Response({"access_token": "access-1", "refresh_token": "refresh-2", "expires_in": 3600}),
            Response({"share_status": "OK", "pass_code_token": "pass-token"}),
            Response(
                {
                    "share_status": "OK",
                    "files": [{"id": "f-1", "kind": "drive#file", "name": "movie.mkv", "size": "4"}],
                    "next_page_token": "",
                }
            ),
            Response({"file_info": {"id": "f-1", "name": "movie.mkv", "size": "4", "web_content_link": "https://download.mypikpak.com/f-1"}}),
        ]
    )
    credential = CredentialPayload(values={"refresh_token": "refresh-1", "client_id": "provided-client", "device_id": "provided-device"})
    provider = PikPakNativeSourceProvider(http_client=transport, credential_resolver=_credential_resolver(credential))
    listing = await provider.list_share(_share("pikpak_share"), parent_ref=None, access_secret=ShareAccessSecret(password="pw-1"))
    client = await provider._client()
    download = await client.get_download_url(source={"share_id": "share-1", "entry_ref": "f-1", "size": 4}, password="pw-1", credential=credential)

    assert listing.entries[0].ref == "f-1"
    assert transport.calls[0][0:2] == ("POST", "https://user.mypikpak.net/v1/auth/token")
    assert transport.calls[0][2]["json"] == {
        "client_id": "provided-client",
        "client_secret": "",
        "grant_type": "refresh_token",
        "refresh_token": "refresh-1",
    }
    assert transport.calls[1][0:2] == ("GET", "https://api-drive.mypikpak.net/drive/v1/share")
    assert transport.calls[1][2]["params"] == {
        "share_id": "share-1",
        "pass_code": "pw-1",
        "thumbnail_size": "SIZE_LARGE",
        "limit": "100",
    }
    assert transport.calls[2][0:2] == ("GET", "https://api-drive.mypikpak.net/drive/v1/share/detail")
    assert transport.calls[2][2]["params"]["page_token"] == ""
    assert transport.calls[2][2]["params"]["pass_code_token"] == "pass-token"
    assert transport.calls[3][0:2] == ("GET", "https://api-drive.mypikpak.net/drive/v1/share/file_info")
    assert transport.calls[3][2]["params"] == {"share_id": "share-1", "file_id": "f-1", "pass_code_token": "pass-token"}
    assert download["url"] == "https://download.mypikpak.com/f-1"
    assert listing.entries[0].size == 4
    assert len(transport.calls) == 4
    for _, _, request in transport.calls[1:]:
        assert request["headers"]["Authorization"] == "Bearer access-1"
        assert request["headers"]["X-Client-ID"] == "provided-client"
        assert request["headers"]["X-Device-ID"] == "provided-device"
        assert request["follow_redirects"] is False
    assert not any(key.lower() in {"authorization", "cookie", "x-captcha-token"} for key in download["headers"])


async def test_wire_client_maps_auth_status_and_invalid_json_without_leaking_body() -> None:
    transport = RecordingTransport([Response({"token": "secret"}, status_code=429)])
    provider = Pan123NativeSourceProvider(http_client=transport)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await provider.list_share(_share("123_share"), parent_ref=None, access_secret=None)

    assert exc_info.value.code == "NATIVE_PROVIDER_RATE_LIMITED"
    assert "secret" not in str(exc_info.value)


async def test_aliyun_wire_cache_isolated_between_credentials() -> None:
    class AccountAwareTransport:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object]]] = []

        async def post(self, url: str, **kwargs: object) -> Response:
            self.calls.append((url, kwargs))
            if url == "https://auth.alipan.com/v2/account/token":
                refresh = str(kwargs["json"]["refresh_token"])
                return Response({"access_token": f"access-{refresh}"})
            if url == "https://api.alipan.com/v2/share_link/get_share_token":
                authorization = str(kwargs["headers"]["Authorization"])
                return Response({"share_token": f"share-{authorization}"})
            if url == "https://api.alipan.com/adrive/v3/file/list":
                return Response({"items": [], "next_marker": ""})
            raise AssertionError(url)

    transport = AccountAwareTransport()
    client = AliyunWireClient(transport)
    first = CredentialPayload(values={"refresh_token": "account-a"})
    second = CredentialPayload(values={"refresh_token": "account-b"})

    await client.list_share(share_id="share-1", parent_ref="0", password="pw", credential=first)
    await client.list_share(share_id="share-1", parent_ref="0", password="pw", credential=second)

    auth_calls = [kwargs for url, kwargs in transport.calls if url.endswith("/account/token")]
    share_calls = [kwargs for url, kwargs in transport.calls if url.endswith("/get_share_token")]
    list_calls = [kwargs for url, kwargs in transport.calls if url.endswith("/file/list")]
    assert [call["json"]["refresh_token"] for call in auth_calls] == ["account-a", "account-b"]
    assert [call["headers"]["Authorization"] for call in share_calls] == ["Bearer access-account-a", "Bearer access-account-b"]
    assert [call["headers"]["Authorization"] for call in list_calls] == ["Bearer access-account-a", "Bearer access-account-b"]


async def test_pikpak_resolve_root_refreshes_account_before_share_access() -> None:
    calls = []

    class Transport:
        async def post(self, url: str, **kwargs: object) -> Response:
            calls.append(("POST", url))
            assert url == "https://user.mypikpak.net/v1/auth/token"
            assert kwargs["json"] == {"client_id": "provided-client", "client_secret": "", "grant_type": "refresh_token", "refresh_token": "refresh-1"}
            return Response({"access_token": "fresh-access"})

        async def get(self, url: str, **kwargs: object) -> Response:
            calls.append(("GET", url))
            assert url == "https://api-drive.mypikpak.net/drive/v1/share"
            assert kwargs["headers"]["Authorization"] == "Bearer fresh-access"
            assert kwargs["headers"]["X-Client-ID"] == "provided-client"
            assert kwargs["headers"]["X-Device-ID"] == "provided-device"
            assert kwargs["params"]["share_id"] == "share-1"
            assert kwargs["params"]["pass_code"] == "pw"
            assert kwargs["follow_redirects"] is False
            return Response({"pass_code_token": "share-token"})

    client = PikPakWireClient(Transport())
    root = await client.resolve_root(
        share_id="share-1",
        password="pw",
        credential=CredentialPayload(values={"refresh_token": "refresh-1", "client_id": "provided-client", "device_id": "provided-device"}),
    )
    assert calls == [("POST", "https://user.mypikpak.net/v1/auth/token"), ("GET", "https://api-drive.mypikpak.net/drive/v1/share")]
    assert root == {"entry_ref": "root", "entry_path": "/", "is_dir": True, "pass_code_token": "share-token"}
