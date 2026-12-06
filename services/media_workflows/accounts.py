"""Resolve each media binding to a drive whose credentials come from their single source.

115 reads CLOUD115_COOKIE from the integration settings; other drives read the Rapid credential
store. Native media storage keeps account metadata and identity only, never a credential copy.
"""

import asyncio

import httpx

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows import pan115_drive
from integrations.media_workflows.credentials import CREDENTIAL_SOURCE, credential_ref, principal_digest, read_cloud115_cookie
from services.netdisk_rapid.errors import NetdiskRapidError

INTEGRATION_SOURCE = "settings:CLOUD115_COOKIE"
_PROVIDER_FIELDS = {"quark": ("cookie",), "uc": ("cookie",), "cloud189": ("cookie", "session_key", "session_secret")}
_REQUIRED_FIELDS = {"quark": {"cookie"}, "uc": {"cookie"}, "cloud189": {"session_key", "session_secret"}}


def credential_source(provider_id: str) -> str:
    return INTEGRATION_SOURCE if provider_id == "pan115" else "netdisk:" + provider_id


def _source_values(provider: str, values: dict) -> dict:
    fields = _PROVIDER_FIELDS.get(provider, ())
    credentials = {key: str(values[key]).strip() for key in fields if isinstance(values.get(key), str) and values[key].strip()}
    if not _REQUIRED_FIELDS.get(provider, {"cookie"}) <= credentials.keys():
        raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "秒传凭据库里该网盘的凭据不完整，请先在秒传设置里补全")
    return credentials


class AccountDrives:
    def __init__(self, library, default_drive, *, credentials=None, cloud_factory=None):
        self.library = library
        self.db = library.db
        self.default = default_drive
        self.credentials = credentials
        self.cloud_factory = cloud_factory
        self._managed = {}
        self._locks = {}
        self._pacing = None

    async def source(self, provider: str) -> tuple[dict, str]:
        """Return the current credentials and the binding reference for their single source."""
        if provider == "pan115":
            cookie = read_cloud115_cookie()
            if not cookie:
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请先在集成设置中配置 CLOUD115_COOKIE")
            return {"cookie": cookie}, credential_ref(cookie)
        if self.credentials is None:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "秒传凭据库未启用，无法读取该网盘的凭据")
        try:
            async with self.credentials.lease(provider) as payload:
                values = dict(payload.values)
            account = await self.credentials.get_account(provider)
        except NetdiskRapidError:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请先在秒传设置里配置该网盘的凭据") from None
        revision = account.credential_revision if account is not None else 0
        return _source_values(provider, values), f"{credential_source(provider)}:{revision}"

    async def probe(self, provider: str, *, root_id: str | None = None) -> str:
        credentials, _ = await self.source(provider)
        if provider != "pan115":
            drive = self._new_cloud(provider, "probe", credentials)
            try:
                principal = await drive.probe()
                if root_id is not None:
                    root = await drive.stat("probe", root_id)
                    if (root.binding_id, root.file_id, root.is_dir) != ("probe", root_id, True):
                        raise MediaWorkflowError("VALIDATION_ERROR", "默认目标必须是该账号中的目录")
                return principal
            finally:
                await drive.close()
        return await self._probe_115(credentials["cookie"], root_id)

    @staticmethod
    async def _probe_115(cookie: str, root_id: str | None) -> str:
        client = pan115_drive._SdkClient(cookie)
        try:
            response = pan115_drive._mapping_response(await client.user_my_info(async_=True))
            info = response.get("data", response)
            ids = {pan115_drive._identifier(info[key]) for key in ("uid", "user_id") if key in info}
            if len(ids) != 1 or "0" in ids:
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 登录响应缺少唯一账号身份")
            if root_id is not None and root_id != "0":
                pan115_drive._input_id(root_id)
                result = pan115_drive._mapping_response(await client.fs_file(root_id, async_=True))
                raw = result.get("data")
                if isinstance(raw, list) and len(raw) == 1:
                    raw = raw[0]
                root = pan115_drive._cloud_entry("probe", raw)
                if root.file_id != root_id or not root.is_dir:
                    raise MediaWorkflowError("VALIDATION_ERROR", "默认目标必须是该账号中的目录")
            return principal_digest(ids.pop())
        except (httpx.HTTPError, OSError, ValueError, TypeError):
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "无法验证该网盘凭据") from None
        finally:
            await client.close()

    def _new_cloud(self, provider, binding_id, credentials):
        if self.cloud_factory is not None:
            drive = self.cloud_factory(provider, binding_id, credentials)
        else:
            from integrations.media_workflows.cloud_drive import CloudDrive

            drive = CloudDrive(provider, binding_id, credentials)
        if self._pacing is not None and hasattr(drive, "configure_pacing"):
            drive.configure_pacing(self._pacing)
        return drive

    async def _enabled_account(self, binding_id):
        account = await self.db.fetchone("SELECT enabled FROM mw_cloud_accounts WHERE binding_id=? AND deleted_at_ms IS NULL", (binding_id,))
        if account is not None and not account["enabled"]:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "该网盘账号已停用")
        return account

    async def _drive(self, binding_id):
        binding = await self.library.binding(binding_id)
        if binding.state == "retired":
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "该网盘绑定已停用")
        account = await self._enabled_account(binding_id)
        if binding.provider_id == "pan115":
            if not binding.credential_ref.startswith(CREDENTIAL_SOURCE + ":"):
                # Accounts that once kept their own cookie must be re-verified against CLOUD115_COOKIE.
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请在网盘账号里重新核验：115 只使用集成设置中的 CLOUD115_COOKIE")
            return self.default
        if account is None:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "该网盘绑定没有对应的网盘账号")
        credentials, revision = await self.source(binding.provider_id)
        cached = self._managed.get(binding_id)
        if cached is not None and cached[0] == revision:
            return cached[1]
        if cached is not None:
            await cached[1].close()
        drive = self._new_cloud(binding.provider_id, binding_id, credentials)
        self._managed[binding_id] = (revision, drive)
        return drive

    def configure_pacing(self, pacing):
        self._pacing = pacing
        for drive in (self.default, *(item[1] for item in self._managed.values())):
            if hasattr(drive, "configure_pacing"):
                drive.configure_pacing(pacing)

    async def close(self):
        for drive in (self.default, *(item[1] for item in self._managed.values())):
            await drive.close()
        self._managed.clear()

    async def _invoke(self, binding_id, method, *args):
        # Keep a cached client alive through the whole operation while credentials rotate.
        async with self._locks.setdefault(binding_id, asyncio.Lock()):
            binding = await self.library.binding(binding_id)
            drive = await self._drive(binding_id)
            try:
                if binding.provider_id != "pan115":
                    observed = await drive.verify_binding(binding_id)
                    if observed != binding.principal_digest:
                        raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "网盘登录账号与绑定身份不符")
                    current = await self.library.binding(binding_id)
                    if current != binding:
                        raise MediaWorkflowError("REVISION_CONFLICT", "账号凭据在操作前发生变化", retryable=True)
                    if method == "verify_binding":
                        return observed
                if method in {"automation_share_page", "automation_receive"}:
                    from integrations.media_workflows.automation_share import AutoSaveShare

                    operation = getattr(AutoSaveShare(drive), method)
                else:
                    operation = getattr(drive, method, None)
                if operation is None:
                    raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "该网盘不支持此操作")
                return await operation(binding_id, *args)
            except MediaWorkflowError as exc:
                state = {"ACCOUNT_IDENTITY_CHANGED": "identity_changed", "CREDENTIAL_UNAVAILABLE": "unavailable"}.get(exc.code)
                if state:
                    await self.library.flag_binding(binding, state)
                raise

    async def verify_default_binding(self):
        return await self.default.verify_default_binding()

    async def verify_binding(self, binding_id):
        return await self._invoke(binding_id, "verify_binding")

    async def list_page(self, binding_id, parent_id, cursor, page_size):
        return await self._invoke(binding_id, "list_page", parent_id, cursor, page_size)

    async def stat(self, binding_id, file_id):
        return await self._invoke(binding_id, "stat", file_id)

    async def free_space_bytes(self, binding_id):
        return await self._invoke(binding_id, "free_space_bytes")

    async def life_list(self, binding_id, payload):
        return await self._invoke(binding_id, "life_list", payload)

    async def life_behavior_detail(self, binding_id, payload):
        return await self._invoke(binding_id, "life_behavior_detail", payload)

    async def mkdir(self, binding_id, parent_id, name, operation_key):
        return await self._invoke(binding_id, "mkdir", parent_id, name, operation_key)

    async def rename(self, binding_id, file_id, name, operation_key):
        return await self._invoke(binding_id, "rename", file_id, name, operation_key)

    async def move(self, binding_id, file_id, parent_id, operation_key):
        return await self._invoke(binding_id, "move", file_id, parent_id, operation_key)

    async def copy(self, binding_id, file_id, parent_id, operation_key):
        return await self._invoke(binding_id, "copy", file_id, parent_id, operation_key)

    async def automation_share_page(self, binding_id, credential, parent, cursor):
        return await self._invoke(binding_id, "automation_share_page", credential, parent, cursor)

    async def automation_receive(self, binding_id, credential, source_id, source_parent, parent):
        return await self._invoke(binding_id, "automation_receive", credential, source_id, source_parent, parent)

    async def remove_empty_dir(self, binding_id, file_id, operation_key):
        return await self._invoke(binding_id, "remove_empty_dir", file_id, operation_key)

    async def delete(self, binding_id, file_id, operation_key):
        return await self._invoke(binding_id, "delete", file_id, operation_key)

    async def resolve_playback(self, binding_id, file_id, user_agent):
        return await self._invoke(binding_id, "resolve_playback", file_id, user_agent)

    async def resolve_share_playback(self, binding_id, credential, file_id, user_agent):
        return await self._invoke(binding_id, "resolve_share_playback", credential, file_id, user_agent)

    async def cloud189_share_manifest(self, binding_id, share):
        return await self._invoke(binding_id, "cloud189_share_manifest", share)

    async def resolve_cloud189_share(self, binding_id, share, leaf, user_agent):
        return await self._invoke(binding_id, "resolve_cloud189_share", share, leaf, user_agent)

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        return await self._invoke(binding_id, "receive_share_file", share_code, receive_code, source_file_id, parent_id)

    async def offline_submit(self, binding_id, magnet, parent_id):
        return await self._invoke(binding_id, "offline_submit", magnet, parent_id)

    async def offline_page(self, binding_id, page):
        return await self._invoke(binding_id, "offline_page", page)
