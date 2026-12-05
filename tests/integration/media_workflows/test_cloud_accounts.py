"""Cloud accounts keep only metadata; 115 reads CLOUD115_COOKIE and other drives read the Rapid credential store."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from integrations.media_workflows.credentials import credential_ref, principal_digest
from ports import settings_provider
from services.netdisk_rapid.errors import NetdiskRapidError

pytestmark = pytest.mark.asyncio
ROOT = "/api/media/cloud-accounts"


class CloudSdk:
    def __init__(self, cookie, calls):
        self.cookie = cookie
        self.calls = calls

    async def user_my_info(self, **kwargs):
        return {"state": True, "data": {"user_id": self.cookie.split(":")[0]}}

    async def fs_files(self, payload, **kwargs):
        self.calls.append((self.cookie, payload["cid"]))
        return {
            "state": True,
            "path": [{"cid": 0}],
            "offset": 0,
            "count": 1,
            "data": [{"fid": "1", "cid": "0", "n": self.cookie.split(":")[0] + ".mkv", "s": 100, "sha": "A" * 40}],
        }

    async def fs_file(self, file_id, **kwargs):
        return {"state": True, "data": [{"cid": str(file_id), "pid": "0", "n": "Library"}]}

    async def close(self):
        pass


class RapidCredentials:
    """Rapid's encrypted credential store keeps one credential per provider."""

    def __init__(self, **values):
        self.values = values
        self.revision = 1

    @asynccontextmanager
    async def lease(self, account_id):
        if account_id not in self.values:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "source credentials are not configured")
        yield SimpleNamespace(values=dict(self.values[account_id]), principal_key=None)

    async def get_account(self, account_id):
        return SimpleNamespace(provider_id=account_id, credential_revision=self.revision) if account_id in self.values else None


class Provider:
    """A non-115 drive whose identity is derived from the cookie it was built with."""

    built = []

    def __init__(self, provider, binding, credentials):
        self.binding, self.credentials = binding, credentials
        Provider.built.append(credentials["cookie"])

    async def probe(self):
        return "principal:" + self.credentials["cookie"].split(":")[0]

    async def verify_binding(self, binding):
        return await self.probe()

    async def list_page(self, binding, parent, cursor, page_size):
        from domain.media_workflows.models import CloudEntry, DirectoryPage

        return DirectoryPage((CloudEntry(binding, "opaque-file", parent, "Film.mkv", False, 10, None, None, None),), None, True)

    async def stat(self, binding, file_id):
        from domain.media_workflows.models import CloudEntry

        return CloudEntry(binding, file_id, "0", "Library", True, 0, None, None, None)

    async def close(self):
        pass


@pytest.fixture
def integration():
    current = SimpleNamespace(CLOUD115_COOKIE="")

    def provider():
        return current

    settings_provider.set_settings_provider(provider)
    yield current
    settings_provider.clear_settings_provider(provider)


@pytest.fixture
def sdk(monkeypatch):
    from integrations.media_workflows import pan115_drive

    calls = []
    monkeypatch.setattr(pan115_drive, "_SdkClient", lambda cookie: CloudSdk(cookie, calls))
    return calls


async def create(client, key, provider="pan115", **extra):
    response = await client.post(ROOT, headers={"Idempotency-Key": key}, json={"provider_id": provider, "name": "fixture " + key, **extra})
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def listing(client, account):
    return await client.get("/api/media/directories", params={"binding_id": account["binding_id"]})


async def test_115_account_reads_the_integration_cookie_and_stores_no_secret(media_client, integration, sdk):
    integration.CLOUD115_COOKIE = "11:secret-one"
    account = await create(media_client, "first")
    assert account["credential_source"] == "settings:CLOUD115_COOKIE" and "secret-one" not in str(account)
    assert await create(media_client, "first") == account
    assert not await media_client.runtime.db.fetchone("SELECT 1 FROM mw_secrets WHERE owner_ref=?", (account["binding_id"],))
    assert (await listing(media_client, account)).status_code == 200
    assert sdk[-1] == ("11:secret-one", "0")

    integration.CLOUD115_COOKIE = "11:secret-two"
    assert (await listing(media_client, account)).status_code == 200
    assert sdk[-1] == ("11:secret-two", "0")
    await media_client.runtime.stop()
    await media_client.runtime.start()
    assert (await listing(media_client, account)).status_code == 200
    assert (await media_client.runtime.library.binding(account["binding_id"])).principal_digest == principal_digest("11")

    integration.CLOUD115_COOKIE = "22:someone-else"
    changed = await listing(media_client, account)
    assert changed.status_code == 409 and changed.json()["error"]["code"] == "ACCOUNT_IDENTITY_CHANGED", changed.text


async def test_account_update_accepts_metadata_only_and_versions(media_client, integration, sdk):
    integration.CLOUD115_COOKIE = "11:cookie"
    account = await create(media_client, "account")
    url = ROOT + "/" + account["binding_id"]
    rejected = await media_client.patch(url, headers={"Idempotency-Key": "credentials"}, json={"expected_revision": 1, "credentials": {"cookie": "x"}})
    assert rejected.status_code == 422
    renamed = await media_client.patch(url, headers={"Idempotency-Key": "rename"}, json={"expected_revision": 1, "name": "renamed", "default_root_id": "42"})
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["data"]["name"], renamed.json()["data"]["revision"]) == ("renamed", 2)
    stale = await media_client.patch(url, headers={"Idempotency-Key": "stale"}, json={"expected_revision": 1, "enabled": False})
    assert stale.status_code == 409
    stopped = await media_client.patch(url, headers={"Idempotency-Key": "stop"}, json={"expected_revision": 2, "enabled": False})
    assert stopped.status_code == 200
    assert (await listing(media_client, account)).status_code == 503


async def test_duplicate_identity_and_missing_sources_are_rejected(media_client, integration, sdk):
    integration.CLOUD115_COOKIE = "11:secret"
    await create(media_client, "first")
    duplicate = await media_client.post(ROOT, headers={"Idempotency-Key": "duplicate"}, json={"provider_id": "pan115", "name": "again"})
    assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "ACCOUNT_ALREADY_EXISTS"
    inline = await media_client.post(
        ROOT, headers={"Idempotency-Key": "inline"}, json={"provider_id": "pan115", "name": "inline", "credentials": {"cookie": "22:own"}}
    )
    assert inline.status_code == 422
    unconfigured = await media_client.post(ROOT, headers={"Idempotency-Key": "quark"}, json={"provider_id": "quark", "name": "quark"})
    assert unconfigured.status_code == 503 and unconfigured.json()["error"]["code"] == "CREDENTIAL_UNAVAILABLE"
    integration.CLOUD115_COOKIE = ""
    missing = await media_client.post(ROOT, headers={"Idempotency-Key": "missing-cookie"}, json={"provider_id": "pan115", "name": "none"})
    assert missing.status_code == 503 and missing.json()["error"]["code"] == "CREDENTIAL_UNAVAILABLE"


async def test_rapid_credentials_drive_other_providers_and_rotate_without_native_copies(media_client):
    rapid = RapidCredentials(quark={"cookie": "q1:session", "temp_dir_id": "9"})
    media_client.runtime.drive.credentials = rapid
    media_client.runtime.drive.cloud_factory = Provider
    Provider.built.clear()
    account = await create(media_client, "quark", provider="quark")
    assert account["credential_source"] == "netdisk:quark"
    assert (await listing(media_client, account)).status_code == 200
    rapid.values["quark"], rapid.revision = {"cookie": "q1:rotated"}, 2
    assert (await listing(media_client, account)).status_code == 200
    assert Provider.built[-1] == "q1:rotated"
    assert not await media_client.runtime.db.fetchone("SELECT 1 FROM mw_secrets WHERE owner_ref=?", (account["binding_id"],))
    result = await media_client.get("/api/media/bindings")
    assert [row["provider_id"] for row in result.json()["data"]] == ["quark"]

    rapid.values["quark"], rapid.revision = {"cookie": "q2:other-user"}, 3
    changed = await listing(media_client, account)
    assert changed.status_code == 409 and changed.json()["error"]["code"] == "ACCOUNT_IDENTITY_CHANGED", changed.text


async def test_migrated_account_is_relinked_only_after_its_identity_is_verified(media_client, integration, sdk):
    integration.CLOUD115_COOKIE = "11:cookie"
    account = await create(media_client, "account")
    db = media_client.runtime.db
    # Accounts that kept their own cookie before migration 018 lose it and wait for verification.
    await db.execute("UPDATE mw_bindings SET state='unavailable',credential_ref='account:legacy:digest' WHERE binding_id=?", (account["binding_id"],))
    assert (await listing(media_client, account)).status_code == 503
    current = (await media_client.get(ROOT + "/" + account["binding_id"])).json()["data"]
    verified = await media_client.post(
        ROOT + "/" + account["binding_id"] + "/verify", headers={"Idempotency-Key": "verify"}, json={"expected_revision": current["revision"]}
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["data"]["state"] == "verified"
    binding = await media_client.runtime.library.binding(account["binding_id"])
    assert binding.credential_ref == credential_ref("11:cookie")
    assert (await listing(media_client, account)).status_code == 200


async def test_archiving_takes_revision_and_force_as_query_parameters(media_client, integration, sdk):
    integration.CLOUD115_COOKIE = "11:cookie"
    account = await create(media_client, "account")
    url = ROOT + "/" + account["binding_id"]
    stale = await media_client.delete(url, params={"expected_revision": 9}, headers={"Idempotency-Key": "stale"})
    assert stale.status_code == 409
    archived = await media_client.delete(url, params={"expected_revision": 1, "force": "true"}, headers={"Idempotency-Key": "archive"})
    assert archived.status_code == 200, archived.text
    assert (await media_client.get(url)).status_code == 404


async def test_managed_account_can_supply_subscription_default_directory(media_client, integration, sdk):
    integration.CLOUD115_COOKIE = "11:cookie"
    account = await create(media_client, "account")
    response = await media_client.patch(
        "/api/media/config",
        headers={"Idempotency-Key": "default"},
        json={
            "expected_revision": 1,
            "patch": {"subscription_defaults": {"target": {"binding_id": account["binding_id"], "root_id": "42"}}},
        },
    )
    assert response.status_code == 200, response.text
    assert await media_client.runtime.library_commands.subscription_directory() == {
        "revision": 2,
        "binding_id": account["binding_id"],
        "root_id": "42",
    }
    assert (await media_client.runtime.library_commands.subscription_directory(for_picker=True))["binding_id"] == account["binding_id"]


async def test_subscription_uses_selected_accounts_folder_when_root_omitted(media_client, integration, sdk):
    from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
    from application.usecases.subscription_entrypoints import library_actor

    integration.CLOUD115_COOKIE = "11:cookie"
    account = await create(media_client, "account")
    binding = account["binding_id"]
    changed = await media_client.patch(ROOT + "/" + binding, headers={"Idempotency-Key": "folder"}, json={"expected_revision": 1, "default_root_id": "42"})
    assert changed.status_code == 200
    body = {"title": "Fixture", "tmdb_id": 1234, "media_type": "movie", "lifecycle": "paused", "target": {"binding_id": binding}}
    response = await media_client.post("/api/media/subscriptions", headers={"Idempotency-Key": "implicit-folder"}, json=body)
    assert response.status_code == 201, response.text
    assert response.json()["data"]["subscription"]["target"] == {"binding_id": binding, "root_id": "42"}
    ensured = await NativeSubscriptionBackend(media_client.runtime).ensure(library_actor("tg", "17"), body, "managed-folder")
    assert ensured["subscription"]["target"] == {"binding_id": binding, "root_id": "42"}


async def test_reenabling_verifies_the_current_source_credentials(media_client, integration, sdk):
    integration.CLOUD115_COOKIE = "11:old"
    account = await create(media_client, "account")
    url = ROOT + "/" + account["binding_id"]
    disabled = await media_client.patch(url, headers={"Idempotency-Key": "disable"}, json={"expected_revision": 1, "enabled": False})
    assert disabled.status_code == 200
    integration.CLOUD115_COOKIE = "11:replacement"
    enabled = await media_client.patch(url, headers={"Idempotency-Key": "enable"}, json={"expected_revision": 2, "enabled": True, "default_root_id": "42"})
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["data"]["state"] == "verified"
    defaults = await media_client.runtime.library_commands.subscription_directory(for_picker=True)
    assert defaults["root_id"] == "42"
