from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.quark_share_client import QuarkShareClient, QuarkShareEntry

pytestmark = pytest.mark.asyncio


class Response:
    def __init__(self, body: object, status_code: int = 200) -> None:
        self.body = body
        self.status_code = status_code

    def json(self) -> object:
        return self.body


class RouteHttp:
    def __init__(self, responses: list[Response]) -> None:
        self.responses = responses
        self.requests: list[tuple[str, str, dict[str, object]]] = []

    async def post(self, url: str, **kwargs):
        self.requests.append(("POST", url, kwargs))
        return self.responses.pop(0)

    async def get(self, url: str, **kwargs):
        self.requests.append(("GET", url, kwargs))
        return self.responses.pop(0)


async def test_open_share_exchanges_password_for_token_without_exposing_cookie() -> None:
    http = RouteHttp([Response({"status": 200, "code": 0, "message": "ok", "data": {"stoken": "share-token"}})])
    client = QuarkShareClient(http)

    result = await client.open_share("share-id", "pw", "cookie-secret")

    assert result.share_id == "share-id"
    assert result.stoken == "share-token"
    method, url, request = http.requests[0]
    assert method == "POST"
    assert url.endswith("/share/sharepage/token?pr=ucpro&fr=pc")
    assert request["json"] == {"pwd_id": "share-id", "passcode": "pw", "share_for_transfer": True}
    assert request["headers"]["Cookie"] == "cookie-secret"
    assert "cookie-secret" not in repr(result)


async def test_list_entries_parses_share_items() -> None:
    http = RouteHttp(
        [
            Response(
                {
                    "status": 200,
                    "code": 0,
                    "data": {
                        "list": [
                            {"fid": "dir", "pdir_fid": "0", "file_name": "folder", "size": 0, "dir": True, "share_fid_token": "dt"},
                            {
                                "fid": "file",
                                "pdir_fid": "dir",
                                "file_name": "a.mkv",
                                "size": 123,
                                "dir": False,
                                "share_fid_token": "ft",
                                "md5": "abc",
                            },
                        ]
                    },
                }
            )
        ]
    )
    client = QuarkShareClient(http)

    result = await client.list_entries(await _session(), "0", "cookie")

    assert result == (
        QuarkShareEntry("dir", "0", "folder", 0, True, "dt", None, None),
        QuarkShareEntry("file", "dir", "a.mkv", 123, False, "ft", "abc", None),
    )


async def test_create_save_and_delete_temporary_folder() -> None:
    http = RouteHttp(
        [
            Response({"status": 200, "code": 0, "data": {"fid": "folder-id"}}),
            Response({"status": 200, "code": 0, "data": {"task_id": "task-id"}}),
            Response({"status": 200, "code": 0, "data": {}}),
        ]
    )
    client = QuarkShareClient(http)
    session = await _session()
    entry = QuarkShareEntry("file", "parent", "a.mkv", 123, False, "fid-token", None, None)

    folder_id = await client.create_folder("0", "SubNotifyHub-Rapid/task", "cookie")
    save_task_id = await client.save_entry(session, entry, folder_id, "cookie")
    await client.delete_entry(folder_id, "cookie")

    assert folder_id == "folder-id"
    assert save_task_id == "task-id"
    assert http.requests[1][2]["json"] == {
        "fid_list": ["file"],
        "fid_token_list": ["fid-token"],
        "to_pdir_fid": "folder-id",
        "pwd_id": "share-id",
        "stoken": "share-token",
        "pdir_fid": "0",
        "exclude_fids": [],
        "pdir_save_all": False,
        "scene": "link",
    }


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"status": 400, "code": 41011, "message": "提取码错误"}, "QUARK_SHARE_PASSWORD_INVALID"),
        ({"status": 404, "code": 32003, "message": "expired"}, "QUARK_SHARE_EXPIRED"),
        ({"status": 429, "code": 429, "message": "slow"}, "QUARK_SHARE_RATE_LIMITED"),
    ],
)
async def test_open_share_maps_failures(body: object, code: str) -> None:
    client = QuarkShareClient(RouteHttp([Response(body)]))

    with pytest.raises(NetdiskRapidError) as exc:
        await client.open_share("share", None, "cookie-secret")

    assert exc.value.code == code
    assert "cookie-secret" not in exc.value.message


@pytest.mark.parametrize("provider", ["quark", "uc"])
@pytest.mark.parametrize("http_status", [200, 404])
async def test_missing_share_status_takes_precedence_over_reused_password_code(provider: str, http_status: int) -> None:
    response = Response({"status": 404, "code": 41011, "message": "分享地址已失效"}, status_code=http_status)
    http = RouteHttp([response])

    with pytest.raises(NetdiskRapidError) as exc:
        await QuarkShareClient(http, provider=provider).open_share("expired-share", None, "cookie-secret")

    assert exc.value.code == "QUARK_SHARE_EXPIRED"
    assert "失效" in exc.value.message
    assert "提取码" not in exc.value.message
    assert "cookie-secret" not in exc.value.message
    assert len(http.requests) == 1


async def test_unknown_share_failure_preserves_sanitized_upstream_diagnostics() -> None:
    client = QuarkShareClient(
        RouteHttp(
            [
                Response(
                    {
                        "status": 400,
                        "code": 49999,
                        "message": "risk control https://pan.quark.cn/private Cookie=cookie-secret",
                    }
                )
            ]
        )
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await client.open_share("share", None, "cookie-secret")

    assert exc.value.code == "QUARK_SHARE_RESPONSE_INVALID"
    assert "status=400" in exc.value.message
    assert "code=49999" in exc.value.message
    assert "risk control" in exc.value.message
    assert "[REDACTED_URL]" in exc.value.message
    assert "cookie-secret" not in exc.value.message


async def _session():
    from services.netdisk_rapid.quark_share_client import QuarkShareSession

    return QuarkShareSession("share-id", "share-token")


async def test_list_entries_fetches_next_page_when_page_is_full() -> None:
    def item(index: int) -> dict[str, object]:
        return {
            "fid": f"f{index}",
            "pdir_fid": "0",
            "file_name": f"{index}.mkv",
            "size": index,
            "dir": False,
            "share_fid_token": f"t{index}",
        }

    http = RouteHttp(
        [
            Response({"status": 200, "code": 0, "data": {"list": [item(index) for index in range(50)]}}),
            Response({"status": 200, "code": 0, "data": {"list": [item(50)]}}),
        ]
    )
    client = QuarkShareClient(http)

    result = await client.list_entries(await _session(), "0", "cookie")

    assert len(result) == 51
    assert http.requests[0][2]["params"]["_page"] == "1"
    assert http.requests[1][2]["params"]["_page"] == "2"


async def test_uc_client_uses_uc_api_origin_and_product() -> None:
    http = RouteHttp([Response({"status": 200, "code": 0, "data": {"stoken": "token"}})])
    client = QuarkShareClient(http, provider="uc")

    await client.open_share("share", None, "cookie")

    assert http.requests[0][1] == "https://pc-api.uc.cn/1/clouddrive/share/sharepage/token?pr=UCBrowser&fr=pc"


async def test_uc_client_uses_uc_wording_for_share_failures() -> None:
    client = QuarkShareClient(RouteHttp([Response({"status": 400, "code": 41011})]), provider="uc")

    with pytest.raises(NetdiskRapidError) as exc:
        await client.open_share("share", None, "cookie")

    assert exc.value.code == "QUARK_SHARE_PASSWORD_INVALID"
    assert "UC" in exc.value.message
    assert "夸克" not in exc.value.message
