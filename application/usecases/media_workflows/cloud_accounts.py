"""Versioned, administrator-owned cloud account metadata; credentials stay in their single source."""

from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.accounts import credential_source

_SELECT = """SELECT a.*,b.provider_id,b.state,b.credential_revision,b.principal_digest,b.credential_ref,d.binding_id IS NOT NULL AS is_default
             FROM mw_cloud_accounts a JOIN mw_bindings b USING(binding_id) LEFT JOIN mw_cloud_defaults d USING(binding_id)"""
_FIELDS = ("binding_id", "provider_id", "name", "credential_source", "default_root_id", "enabled", "revision", "state", "credential_revision", "is_default")


def _public(row):
    return {key: bool(row[key]) if key in {"enabled", "is_default"} else row[key] for key in _FIELDS}


def _check_revision(row, revision):
    if row["revision"] != revision:
        raise MediaWorkflowError("REVISION_CONFLICT", "网盘账号已修改")


class CloudAccounts:
    def __init__(self, library, requests, drives):
        self.library, self.requests, self.drives = library, requests, drives
        self.db = library.db

    async def _row(self, binding_id, *, tx=None):
        row = await (tx or self.db).fetchone(_SELECT + " WHERE a.binding_id=? AND a.deleted_at_ms IS NULL", (binding_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "网盘账号不存在")
        return row

    async def get(self, binding_id):
        return _public(await self._row(binding_id))

    async def list(self):
        return [_public(row) for row in await self.db.fetchall(_SELECT + " WHERE a.deleted_at_ms IS NULL ORDER BY a.created_at_ms,a.binding_id")]

    async def create(self, context, key, body):
        """Name an account whose identity is probed with the provider's single credential source."""
        request = body.model_dump()
        previous = await self.requests.replay(context.actor_key, "cloud-account.create", key, request)
        if previous is not None:
            return previous
        principal = await self.drives.probe(body.provider_id)
        _, reference = await self.drives.source(body.provider_id)
        reference = reference if body.provider_id == "pan115" else credential_source(body.provider_id)

        async def command(tx):
            old = await tx.fetchone(
                """SELECT b.binding_id,a.binding_id AS account_id,a.deleted_at_ms FROM mw_bindings b LEFT JOIN mw_cloud_accounts a USING(binding_id)
                   WHERE b.provider_id=? AND b.principal_digest=?""",
                (body.provider_id, principal),
            )
            if old and old["account_id"] and old["deleted_at_ms"] is None:
                raise MediaWorkflowError("ACCOUNT_ALREADY_EXISTS", "该网盘身份已有账号，请直接编辑原账号")
            binding_id = old["binding_id"] if old else uuid4().hex
            now = self.library.jobs.clock()
            await tx.execute(
                """INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,verified_at_ms,created_at_ms)
                   VALUES(?,?,?,?,'verified',?,?) ON CONFLICT(binding_id) DO UPDATE SET state='verified',credential_ref=excluded.credential_ref,
                   credential_revision=credential_revision+1,verified_at_ms=excluded.verified_at_ms""",
                (binding_id, body.provider_id, principal, reference, now, now),
            )
            await tx.execute(
                """INSERT INTO mw_cloud_accounts(binding_id,name,credential_source,created_at_ms,updated_at_ms) VALUES(?,?,?,?,?)
                   ON CONFLICT(binding_id) DO UPDATE SET name=excluded.name,credential_source=excluded.credential_source,deleted_at_ms=NULL,
                   enabled=1,default_root_id='0',revision=revision+1,updated_at_ms=excluded.updated_at_ms""",
                (binding_id, body.name, credential_source(body.provider_id), now, now),
            )
            await self._fill_default(tx, body.provider_id)
            return 201, _public(await self._row(binding_id, tx=tx))

        return await self.requests.execute(context.actor_key, "cloud-account.create", key, request, command)

    async def update(self, context, key, binding_id, body):
        patch = body.model_dump(exclude_unset=True, exclude={"expected_revision"})
        if any(value is None for value in patch.values()):
            raise MediaWorkflowError("VALIDATION_ERROR", "账号字段不能清空为 null")
        request = {"binding_id": binding_id, "expected_revision": body.expected_revision, **patch}
        previous = await self.requests.replay(context.actor_key, "cloud-account.update", key, request)
        if previous is not None:
            return previous
        existing = await self._row(binding_id)
        _check_revision(existing, body.expected_revision)
        observed = await self._reenable_identity(existing, patch)
        if "default_root_id" in patch and observed is None:
            root = await self.drives.stat(binding_id, patch["default_root_id"])
            if (root.binding_id, root.file_id, root.is_dir) != (binding_id, patch["default_root_id"], True):
                raise MediaWorkflowError("VALIDATION_ERROR", "默认目标必须是该账号中的目录")

        async def command(tx):
            current = await self._row(binding_id, tx=tx)
            _check_revision(current, body.expected_revision)
            now = self.library.jobs.clock()
            if observed is not None:
                await self._mark_verified(tx, current, observed, now)
            enabled = patch.get("enabled", bool(current["enabled"]))
            await tx.execute(
                "UPDATE mw_cloud_accounts SET name=?,default_root_id=?,enabled=?,revision=revision+1,updated_at_ms=? WHERE binding_id=?",
                (patch.get("name", current["name"]), patch.get("default_root_id", current["default_root_id"]), enabled, now, binding_id),
            )
            if not enabled:
                await tx.execute("UPDATE mw_bindings SET state='retired' WHERE binding_id=?", (binding_id,))
                await tx.execute("DELETE FROM mw_cloud_defaults WHERE binding_id=?", (binding_id,))
            await self._fill_default(tx, current["provider_id"], promoting=not enabled and current["is_default"])
            return 200, _public(await self._row(binding_id, tx=tx))

        return await self.requests.execute(context.actor_key, "cloud-account.update", key, request, command)

    async def _reenable_identity(self, existing, patch):
        """Re-enabling proves the current source still reaches the bound identity before the binding is trusted again."""
        if not patch.get("enabled") or existing["enabled"] and existing["state"] == "verified":
            return None
        observed = await self.drives.probe(existing["provider_id"], root_id=patch.get("default_root_id"))
        if observed != existing["principal_digest"]:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "当前凭据属于另一个账号，请为它新建账号")
        _, reference = await self.drives.source(existing["provider_id"])
        return reference if existing["provider_id"] == "pan115" else credential_source(existing["provider_id"])

    async def _mark_verified(self, tx, current, reference, now):
        await tx.execute(
            "UPDATE mw_bindings SET state='verified',credential_ref=?,credential_revision=credential_revision+?,verified_at_ms=? WHERE binding_id=?",
            (reference, int(reference != current["credential_ref"]), now, current["binding_id"]),
        )

    async def verify(self, context, key, binding_id, revision):
        request = {"binding_id": binding_id, "expected_revision": revision}
        previous = await self.requests.replay(context.actor_key, "cloud-account.verify", key, request)
        if previous is not None:
            return previous
        row = await self._row(binding_id)
        _check_revision(row, revision)
        if not row["enabled"]:
            raise MediaWorkflowError("INVALID_STATE", "请先启用网盘账号")
        observed = await self.drives.probe(row["provider_id"])
        _, reference = await self.drives.source(row["provider_id"])
        reference = reference if row["provider_id"] == "pan115" else credential_source(row["provider_id"])

        async def command(tx):
            current = await self._row(binding_id, tx=tx)
            _check_revision(current, revision)
            if observed != current["principal_digest"]:
                await tx.execute("UPDATE mw_bindings SET state='identity_changed' WHERE binding_id=?", (binding_id,))
                raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "当前凭据属于另一个账号，请为它新建账号")
            await self._mark_verified(tx, current, reference, self.library.jobs.clock())
            await self._fill_default(tx, current["provider_id"])
            return 200, _public(await self._row(binding_id, tx=tx))

        return await self.requests.execute(context.actor_key, "cloud-account.verify", key, request, command)

    async def _fill_default(self, tx, provider, *, promoting=False):
        added = await tx.execute(
            """INSERT OR IGNORE INTO mw_cloud_defaults(provider_id,binding_id)
            SELECT b.provider_id,b.binding_id FROM mw_bindings b JOIN mw_cloud_accounts a USING(binding_id)
            WHERE b.provider_id=? AND b.state='verified' AND a.enabled=1 AND a.deleted_at_ms IS NULL ORDER BY a.created_at_ms,a.binding_id LIMIT 1""",
            (provider,),
        )
        if added and promoting:
            await tx.execute(
                "UPDATE mw_cloud_accounts SET revision=revision+1 WHERE binding_id=(SELECT binding_id FROM mw_cloud_defaults WHERE provider_id=?)", (provider,)
            )

    async def set_default(self, context, key, binding_id, revision):
        async def command(tx):
            account = await self._row(binding_id, tx=tx)
            _check_revision(account, revision)
            if not account["enabled"] or account["state"] != "verified":
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "默认账号必须已启用并通过身份验证")
            if not account["is_default"]:
                old = await tx.fetchone("SELECT binding_id FROM mw_cloud_defaults WHERE provider_id=?", (account["provider_id"],))
                await tx.execute(
                    "INSERT INTO mw_cloud_defaults VALUES (?,?) ON CONFLICT(provider_id) DO UPDATE SET binding_id=excluded.binding_id",
                    (account["provider_id"], binding_id),
                )
                await tx.execute("UPDATE mw_cloud_accounts SET revision=revision+1 WHERE binding_id IN (?,?)", (binding_id, old[0] if old else None))
            return 200, _public(await self._row(binding_id, tx=tx))

        return await self.requests.execute(context.actor_key, "cloud-account.default", key, {"binding_id": binding_id, "expected_revision": revision}, command)

    async def usage(self, binding_id, *, tx=None):
        await self._row(binding_id, tx=tx)
        rows = await (tx or self.db).fetchall(
            """SELECT 'subscription' kind,subscription_id id,title name FROM mw_subscriptions
                WHERE binding_id=? AND lifecycle<>'archived'
            UNION ALL SELECT 'strm_profile',profile_id,name FROM mw_strm_profiles WHERE binding_id=? AND archived_at_ms IS NULL
            UNION ALL SELECT 'automation',task_id,json_extract(definition_json,'$.name') FROM mw_automation_tasks
                WHERE json_extract(definition_json,'$.target.binding_id')=? AND archived=0
            UNION ALL SELECT 'share_playback',source_id,relative_path FROM mw_share_play_sources WHERE binding_id=? AND revoked_at_ms IS NULL
            ORDER BY kind,id""",
            (binding_id,) * 4,
        )
        return {"items": [dict(row) for row in rows]}

    async def delete(self, context, key, binding_id, revision, force):
        async def command(tx):
            account = await self._row(binding_id, tx=tx)
            _check_revision(account, revision)
            dependencies = await self.usage(binding_id, tx=tx)
            if dependencies["items"] and not force:
                raise MediaWorkflowError("ACCOUNT_IN_USE", "该账号仍有任务或播放授权在使用", details=dependencies)
            now = self.library.jobs.clock()
            await tx.execute("UPDATE mw_bindings SET state='retired',credential_revision=credential_revision+1 WHERE binding_id=?", (binding_id,))
            await tx.execute(
                "UPDATE mw_cloud_accounts SET deleted_at_ms=?,enabled=0,revision=revision+1,updated_at_ms=? WHERE binding_id=?", (now, now, binding_id)
            )
            await tx.execute("DELETE FROM mw_cloud_defaults WHERE binding_id=?", (binding_id,))
            await self._fill_default(tx, account["provider_id"], promoting=account["is_default"])
            return 200, _public(await tx.fetchone(_SELECT + " WHERE a.binding_id=?", (binding_id,)))

        return await self.requests.execute(
            context.actor_key, "cloud-account.delete", key, {"binding_id": binding_id, "expected_revision": revision, "force": force}, command
        )
