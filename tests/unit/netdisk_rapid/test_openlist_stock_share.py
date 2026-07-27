from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, TemporaryResourceRecord
from services.netdisk_rapid.openlist_client import OpenListPage
from services.netdisk_rapid.openlist_stock_share import StockOpenListShareStorageGateway
from services.netdisk_rapid.openlist_storage_credentials import AliyunShareCredential

pytestmark = pytest.mark.asyncio


class StockApi:
    def __init__(self) -> None:
        self.created: list[dict[str, object]] = []
        self.deleted: list[int] = []
        self.listed: list[tuple[str, int, int, bool]] = []
        self.pages: dict[str, tuple[dict[str, object], ...]] = {}
        self.items: dict[str, dict[str, object]] = {}

    async def create_storage(self, **kwargs: object) -> int:
        self.created.append(kwargs)
        return 17

    async def delete_storage(self, storage_id: int) -> None:
        self.deleted.append(storage_id)

    async def list_path(self, path: str, *, page: int, per_page: int, refresh: bool = False) -> OpenListPage:
        self.listed.append((path, page, per_page, refresh))
        return OpenListPage(self.pages.get(path, ()), page, per_page, total=len(self.pages.get(path, ())))

    async def get_path_item(self, path: str) -> dict[str, object]:
        return dict(self.items[path])


def detected_123(password: str | None = "password-secret") -> DetectedShare:
    return DetectedShare("123_share", "share-secret", password, "https://www.123pan.com/s/share-secret", "high")


def detected_pikpak(password: str | None = "pikpak-password") -> DetectedShare:
    return DetectedShare("pikpak_share", "pikpak-share", password, "https://mypikpak.com/s/pikpak-share", "high")


@pytest.mark.parametrize(
    ("provider", "driver", "expected"),
    [
        ("baidu_share", "BaiduShare2", {"root_folder_path": "/", "surl": "sid", "pwd": "pw"}),
        ("189_share", "189Share", {"root_folder_id": "", "share_id": "sid", "share_pwd": "pw"}),
        ("thunder_share", "ThunderShare", {"root_folder_id": "", "share_id": "sid", "share_pwd": "pw"}),
        (
            "guangya_share",
            "GuangYaPanShare",
            {
                "root_folder_id": "",
                "share_id": "sid",
                "share_pwd": "pw",
                "device_id": "",
                "page_size": 200,
                "order_by": 0,
                "sort_type": 0,
            },
        ),
    ],
)
async def test_powerlist_share_driver_additions(provider: str, driver: str, expected: dict[str, object]) -> None:
    api = StockApi()

    result = await StockOpenListShareStorageGateway(api).create_temporary_storage(DetectedShare(provider, "sid", "pw", "https://fixture.invalid/s/sid", "high"))

    assert api.created[0]["driver"] == driver
    assert json.loads(str(api.created[0]["addition"])) == expected
    assert "sid" not in result.mount_path
    assert "sid" not in result.source_identity
    assert "sid" not in str(api.created[0]["remark"])
    assert "pw" not in repr(result)
    assert "pw" not in str(api.created[0]["remark"])


@pytest.mark.parametrize(
    ("provider", "password_field"),
    [
        ("baidu_share", "pwd"),
        ("189_share", "share_pwd"),
        ("thunder_share", "share_pwd"),
        ("guangya_share", "share_pwd"),
    ],
)
async def test_powerlist_share_driver_defaults_missing_password_to_empty_string(provider: str, password_field: str) -> None:
    api = StockApi()

    await StockOpenListShareStorageGateway(api).create_temporary_storage(DetectedShare(provider, "sid", None, "https://fixture.invalid/s/sid", "high"))

    assert json.loads(str(api.created[0]["addition"]))[password_field] == ""


async def test_123_gateway_creates_stock_driver_payload_without_plaintext_mount_identity() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api)

    result = await gateway.create_temporary_storage(detected_123())

    assert api.created == [
        {
            "mount_path": result.mount_path,
            "driver": "123PanShare",
            "addition": '{"sharekey":"share-secret","sharepassword":"password-secret","root_folder_id":"0","accesstoken":""}',
            "remark": "SubNotifyHub Rapid temporary 123云盘 source",
            "web_proxy": True,
        }
    ]
    assert result.resource_id == "17"
    assert result.file_id == "17"
    assert result.mount_path.startswith("/SubNotifyHub-Rapid-123-")
    assert "share-secret" not in result.mount_path
    assert "share-secret" not in result.source_identity
    assert "password-secret" not in repr(result)


async def test_123_gateway_defaults_missing_password_to_empty_string() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api)

    await gateway.create_temporary_storage(detected_123(password=None))

    assert '"sharepassword":""' in str(api.created[0]["addition"])


async def test_pikpak_gateway_creates_stock_driver_payload() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api)

    result = await gateway.create_temporary_storage(detected_pikpak())

    assert api.created == [
        {
            "mount_path": result.mount_path,
            "driver": "PikPakShare",
            "addition": (
                '{"root_folder_id":"","share_id":"pikpak-share","share_pwd":"pikpak-password","platform":"web","device_id":"","use_transcoding_address":false}'
            ),
            "remark": "SubNotifyHub Rapid temporary PikPak source",
            "web_proxy": True,
        }
    ]
    assert result.provider == "pikpak_share"
    assert result.mount_path.startswith("/SubNotifyHub-Rapid-PikPak-")
    assert "pikpak-share" not in result.mount_path
    assert "pikpak-password" not in repr(result)


async def test_pikpak_gateway_defaults_missing_password_to_empty_string() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api)

    await gateway.create_temporary_storage(detected_pikpak(password=None))

    assert '"share_pwd":""' in str(api.created[0]["addition"])


async def test_stock_gateway_rejects_unmapped_provider_before_admin_mutation() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api)

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.create_temporary_storage(DetectedShare("unsupported_share", "sid", None, "https://fixture.invalid/s/sid", "high"))

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"
    assert api.created == []


async def test_stock_gateway_recursively_selects_first_file_and_refreshes_listing() -> None:
    api = StockApi()
    api.pages = {
        "/mount": (
            {"name": "Z-folder", "is_dir": True, "id": "z"},
            {"name": "A-folder", "is_dir": True, "id": "a"},
        ),
        "/mount/A-folder": ({"name": "a.mkv", "is_dir": False, "id": "file-a"},),
        "/mount/Z-folder": ({"name": "z.mkv", "is_dir": False, "id": "file-z"},),
    }
    api.items["/mount/A-folder/a.mkv"] = {
        "name": "a.mkv",
        "size": 123,
        "is_dir": False,
        "raw_url": "https://openlist.example/d/a",
    }
    gateway = StockOpenListShareStorageGateway(api)
    temporary = TemporaryResourceRecord(
        resource_id="17",
        resource_type="openlist_storage",
        provider="123_share",
        mount_path="/mount",
        file_id="17",
        source_identity="source",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        cleanup_status="pending",
    )

    result = await gateway.get_dynamic_share_item(temporary)

    assert result["path"] == "/mount/A-folder/a.mkv"
    assert result["name"] == "a.mkv"
    assert api.listed == [
        ("/mount", 1, 100, True),
        ("/mount/A-folder", 1, 100, True),
    ]


async def test_stock_gateway_reports_empty_share() -> None:
    gateway = StockOpenListShareStorageGateway(StockApi())
    temporary = TemporaryResourceRecord(
        resource_id="17",
        resource_type="openlist_storage",
        provider="123_share",
        mount_path="/mount",
        file_id="17",
        source_identity="source",
        expires_at=datetime.now(UTC),
        cleanup_status="pending",
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.get_dynamic_share_item(temporary)

    assert exc.value.code == "OPENLIST_SHARE_NO_FILE"


async def test_stock_gateway_deletes_numeric_upstream_storage_id() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api)
    temporary = TemporaryResourceRecord(
        resource_id="internal",
        resource_type="openlist_storage",
        provider="123_share",
        mount_path="/mount",
        file_id="17",
        source_identity="source",
        expires_at=datetime.now(UTC),
        cleanup_status="pending",
    )

    await gateway.delete_temporary_storage(temporary)

    assert api.deleted == [17]


def detected_aliyun(password: str | None = "aliyun-share-pwd") -> DetectedShare:
    return DetectedShare("aliyun_share", "aliyun-share-id", password, "https://www.alipan.com/s/aliyun-share-id", "high")


class AliyunCredentialStub:
    """凭证网关桩：get_aliyun 返回账号存储的 refresh_token。"""

    def __init__(self, refresh_token: str = "__ALIYUN_RT_SENTINEL__") -> None:
        self._refresh_token = refresh_token
        self.calls = 0

    async def get_aliyun(self, refresh: bool = False):
        self.calls += 1
        return AliyunShareCredential(storage_id=9, mount_path="/阿里云盘", refresh_token=self._refresh_token)


async def test_aliyun_gateway_injects_refresh_token_from_account_storage() -> None:
    api = StockApi()
    creds = AliyunCredentialStub()
    gateway = StockOpenListShareStorageGateway(api, aliyun_credential_gateway=creds)

    result = await gateway.create_temporary_storage(detected_aliyun())

    assert creds.calls == 1
    assert api.created == [
        {
            "mount_path": result.mount_path,
            "driver": "AliyundriveShare",
            "addition": (
                '{"refresh_token":"__ALIYUN_RT_SENTINEL__","share_id":"aliyun-share-id","share_pwd":"aliyun-share-pwd",'
                '"order_by":"name","order_direction":"ASC"}'
            ),
            "remark": "SubNotifyHub Rapid temporary 阿里云盘 source",
            "web_proxy": True,
        }
    ]
    assert result.provider == "aliyun_share"
    assert result.mount_path.startswith("/SubNotifyHub-Rapid-阿里云盘-")
    # 敏感边界：refresh_token 不得出现在挂载路径 / source_identity / repr。
    assert "__ALIYUN_RT_SENTINEL__" not in result.mount_path
    assert "__ALIYUN_RT_SENTINEL__" not in result.source_identity
    assert "__ALIYUN_RT_SENTINEL__" not in repr(result)
    assert "aliyun-share-id" not in result.mount_path


async def test_aliyun_gateway_defaults_missing_password_to_empty_string() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api, aliyun_credential_gateway=AliyunCredentialStub())

    await gateway.create_temporary_storage(detected_aliyun(password=None))

    assert '"share_pwd":""' in str(api.created[0]["addition"])


async def test_aliyun_gateway_without_credential_gateway_reports_not_configured() -> None:
    api = StockApi()
    gateway = StockOpenListShareStorageGateway(api)  # 未注入阿里凭证网关

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.create_temporary_storage(detected_aliyun())

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"
    assert api.created == []
