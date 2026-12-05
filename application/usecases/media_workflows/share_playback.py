"""Revocable STRM files for verified share leaves; materialize a copy only when requested."""

import asyncio
import binascii
import hashlib
import hmac
import json
import secrets
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import asdict
from pathlib import Path, PurePosixPath
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobCommand
from domain.media_workflows.share_links import cloud189_share_credential
from services.media_workflows.config import MediaConfig
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.library.parser import VIDEO_EXTENSIONS
from services.media_workflows.library.share_naming import share_targets
from services.media_workflows.strm.paths import path_key, safe_output_path
from services.media_workflows.strm.play_roots import copy_root_spec
from services.media_workflows.strm.share_files import publish_share_file, release_share_file
from services.media_workflows.strm.url_parameters import DEFAULT_PARAMETERS, playback_url, source_query


def forbidden():
    return MediaWorkflowError("PLAYBACK_FORBIDDEN", "播放授权无效或已撤销")


def view(row):
    return {key: row[key] for key in ("source_id", "binding_id", "relative_path", "created_at_ms", "revoked_at_ms")}


class SharePlayback:
    def __init__(self, workbench, library, drive, copies, roots):
        self.workbench, self.library, self.drive, self.copies, self.roots = workbench, library, drive, copies, roots
        self.db, self.secrets, self.requests, self.jobs = workbench.db, workbench.secrets, workbench.requests, workbench.jobs

    async def queue_strm(self, context, key, body):
        async def command(tx):
            job, manifest = await self.workbench._snapshot(tx, body["analysis_id"])
            if job["revision"] != body["expected_revision"] or job["state"] != "succeeded" or not manifest["complete"]:
                raise MediaWorkflowError("PLAN_STALE", "分享分析版本已变化或清单不完整")
            binding = await self.library.binding(body["binding_id"], tx=tx)
            source = json.loads(job["input_json"])
            credential = await self.secrets.get(source["secret_ref"], purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock(), tx=tx)
            if (
                binding.state != "verified"
                or binding.provider_id != credential.get("provider", "pan115")
                or credential.get("binding_id", binding.binding_id) != binding.binding_id
            ):
                raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "分享来源与生成账号不匹配")
            config_row = await tx.fetchone(
                "SELECT c.revision,c.payload_json FROM mw_config_versions c JOIN mw_runtime_control r ON c.revision=r.active_config_revision"
            )
            config = MediaConfig.model_validate_json(config_row["payload_json"])
            entries = self.workbench._select(manifest["entries"], {"entry_keys": body["entry_keys"]})
            entries = share_targets(entries, config.organization, mode=body.get("mode") or source["mode"], video_only=True)
            args = {
                **body,
                "analysis_revision": job["revision"],
                "entries": entries,
                "secret_ref": source["secret_ref"],
                "url_parameters": config.strm.url_parameters,
                "base_url": body.get("base_url") or config.strm.base_url,
                "output_root": body.get("output_root") or config.playback.share_output_root,
                "target_root_id": body.get("target_root_id") or copy_root_spec(config.playback.model_dump(), binding.binding_id),
            }
            if not args["base_url"] or not args["output_root"]:
                raise MediaWorkflowError("VALIDATION_ERROR", "请配置分享 STRM 输出目录和播放基地址")
            paths = [
                path_key(safe_output_path(Path(args["output_root"]), str(PurePosixPath(item["target_relative_path"]).with_suffix(".strm")), self.roots))
                for item in entries
            ]
            if len(set(paths)) != len(paths):
                raise MediaWorkflowError("PATH_CONFLICT", "所选视频生成的 STRM 路径重复")
            receipt = await self.jobs.create_in(
                tx, JobCommand("share.strm", body["analysis_id"], uuid4().hex, args, config_row["revision"], LIBRARY_OWNER, context)
            )
            return 202, asdict(receipt)

        return await self.requests.execute(context.actor_key, "share-strm.create", key, body, command)

    async def execute_strm(self, execution):
        args, items = execution.job["input"], []
        for index, leaf in enumerate(args["entries"]):
            step = "share_strm:" + leaf["entry_key"]
            try:
                async with self.db.transaction() as tx:
                    await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
                    saved = await tx.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?", (execution.claim.job_id, step))
                    if saved:
                        source = json.loads(saved[0])["source"]
                    else:
                        _, result = await self._create_sources(tx, args, args["binding_id"], args["secret_ref"], [leaf])
                        source = result["items"][0]
                        await self.jobs.checkpoint_in(
                            tx, execution.claim, step, {"source": source, "processed": index, "total": len(args["entries"]), "unit": "files"}
                        )
                await self._publish(201, {"items": [source]}, claim=execution.claim)
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}:
                    raise
                return JobOutcome("waiting_review", {"generated": len(items), "items": items}, code=exc.code)
            items.append(source)
            await self.jobs.checkpoint(
                execution.claim, step, {"state": "confirmed", "source": source, "processed": index + 1, "total": len(args["entries"]), "unit": "files"}
            )
        return JobOutcome("succeeded", {"generated": len(items), "items": items})

    async def control_strm(self, execution):
        async with self.db.transaction() as tx:
            row = await self.jobs.assert_fence(tx, execution.claim)
        if row["cancel_requested_at_ms"] is not None or row["error_code"] == "TASK_TIMEOUT":
            # Completed files remain usable; unfinished reservations are revoked.
            steps = await self.db.fetchall(
                "SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key LIKE 'share_strm:%'", (execution.claim.job_id,)
            )
            generated = 0
            from services.media_workflows.strm.share_files import share_file_matches

            for step in steps:
                source = json.loads(step[0])["source"]
                async with self.db.transaction() as tx:
                    await self.jobs.assert_fence(tx, execution.claim)
                    saved = await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=?", (source["source_id"],))
                    if saved is None or saved["revoked_at_ms"] is not None:
                        continue
                    secret = await self.secrets.get(saved["token_ref"], purpose="playback_grant", owner_ref=saved["source_id"], now_ms=self.jobs.clock(), tx=tx)
                    if await asyncio.to_thread(
                        share_file_matches, Path(saved["output_root"]), saved["relative_path"], self.roots, self._content(saved, secret)
                    ):
                        generated += 1
                    else:
                        await tx.execute(
                            "UPDATE mw_share_play_sources SET revoked_at_ms=?,path_key=? WHERE source_id=?",
                            (self.jobs.clock(), "revoked:" + source["source_id"], source["source_id"]),
                        )
                        await self.secrets.revoke(saved["token_ref"], purpose="playback_grant", owner_ref=saved["source_id"], now_ms=self.jobs.clock(), tx=tx)
            return JobOutcome("cancelled" if row["cancel_requested_at_ms"] is not None else "failed", {"generated": generated}, code=row["error_code"])
        return JobOutcome("queued")

    async def issue(self, context, key, body):
        async def create(tx):
            job, manifest = await self.workbench._snapshot(tx, body["analysis_id"])
            if job["revision"] != body["expected_revision"] or not manifest["complete"]:
                raise MediaWorkflowError("PLAN_STALE", "分享清单不完整或版本已变更")
            selected = set(body["entry_keys"])
            entries = [leaf for leaf in manifest["entries"] if leaf["entry_key"] in selected]
            if len(entries) != len(selected):
                raise MediaWorkflowError("NOT_FOUND", "分享清单缺少选定文件")
            binding = await self.library.binding(body["binding_id"], tx=tx)
            share = json.loads(job["input_json"])["secret_ref"]
            credential = await self.secrets.get(share, purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock(), tx=tx)
            if binding.provider_id != credential.get("provider", "pan115") or credential.get("binding_id", binding.binding_id) != binding.binding_id:
                raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "分享来源与签发的目标账号不符")
            if binding.state != "verified":
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "分享授权需要已验证的网盘账号")
            config = MediaConfig.model_validate_json(
                (
                    await tx.fetchone(
                        "SELECT payload_json FROM mw_config_versions WHERE revision=(SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1)"
                    )
                )[0]
            )
            entries = share_targets(entries, config.organization, mode=body.get("mode") or json.loads(job["input_json"])["mode"], video_only=True)
            return await self._create_sources(tx, body, binding.binding_id, share, entries)

        return await self._publish(*await self.requests.execute(context.actor_key, "share-playback.issue", key, body, create))

    async def cloud189_manifest(self, body):
        binding = await self.library.binding(body["binding_id"])
        if binding.state != "verified" or binding.provider_id != "cloud189":
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "天翼云分享需要已验证的天翼云账号")
        source = cloud189_share_credential(body["url"], body.get("password"))
        manifest = await self.drive.cloud189_share_manifest(binding.binding_id, source)
        proof = {"binding_id": binding.binding_id, "provider_id": "cloud189", "share_code": source["share_code"], **manifest}
        digest = self.requests.vault.request_hmac(json.dumps(proof, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())
        return {"manifest_digest": digest, **manifest}

    async def issue_cloud189(self, context, key, body):
        args = (context.actor_key, "share-playback.cloud189.issue", key, body)
        previous = await self.requests.replay(*args)
        if previous:
            return await self._publish(*previous)
        manifest = await self.cloud189_manifest(body)
        if not hmac.compare_digest(manifest["manifest_digest"], body["manifest_digest"]):
            raise MediaWorkflowError("PLAN_STALE", "天翼云分享清单已变化")
        ids = set(body["file_ids"])
        entries = [leaf for leaf in manifest["entries"] if leaf["id"] in ids]
        if len(entries) != len(ids):
            raise MediaWorkflowError("NOT_FOUND", "天翼云分享清单不包含所选文件")
        entries = [leaf for leaf in entries if PurePosixPath(leaf["relative_path"]).suffix.lstrip(".").casefold() in VIDEO_EXTENSIONS]
        if not entries:
            raise MediaWorkflowError("VALIDATION_ERROR", "所选范围没有可生成 STRM 的视频")

        async def command(tx):
            binding = await self.library.binding(body["binding_id"], tx=tx)
            if binding.provider_id != "cloud189" or binding.state != "verified":
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "天翼云账号已停用")
            source = {**cloud189_share_credential(body["url"], body.get("password")), "share_id": manifest["share_id"], "binding_id": binding.binding_id}
            reference = await self.secrets.put(source, purpose="share_access", owner_ref=LIBRARY_OWNER, created_at_ms=self.jobs.clock(), tx=tx)
            return await self._create_sources(tx, body, binding.binding_id, reference, entries)

        return await self._publish(*await self.requests.execute(*args, command))

    async def _create_sources(self, tx, body, binding_id, share, entries):
        raw = await tx.fetchone("SELECT c.payload_json FROM mw_config_versions c JOIN mw_runtime_control r ON c.revision=r.active_config_revision")
        config = MediaConfig.model_validate_json(raw[0])
        base = body.get("base_url") or config.strm.base_url
        root = body.get("output_root") or config.playback.share_output_root
        if not base or not root:
            raise MediaWorkflowError("VALIDATION_ERROR", "请配置分享 STRM 输出目录和播放基地址")
        now = self.jobs.clock()
        items = []
        credential = await self.secrets.get(share, purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=now, tx=tx)
        for leaf in entries:
            if leaf.get("size") is None:
                raise MediaWorkflowError("SCAN_INCOMPLETE", "所选文件没有可核验的大小")
            relative = str(PurePosixPath(leaf.get("target_relative_path", leaf["relative_path"])).with_suffix(".strm"))
            path = safe_output_path(Path(root), relative, self.roots)
            identity = path_key(path)
            previous = await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE path_key=?", (identity,))
            if previous is not None and previous["revoked_at_ms"] is not None:
                await asyncio.to_thread(release_share_file, previous, self.roots)
                await tx.execute("UPDATE mw_share_play_sources SET path_key=? WHERE source_id=?", ("revoked:" + previous["source_id"], previous["source_id"]))
                previous = None
            if previous is not None or await tx.fetchone("SELECT 1 FROM mw_artifacts WHERE path_key=?", (identity,)) or path.exists():
                raise MediaWorkflowError("PATH_CONFLICT", "分享 STRM 输出路径已登记")
            sid, gid, token = "share_" + uuid4().hex, uuid4().hex, secrets.token_urlsafe(32)
            target_root = body.get("target_root_id") or copy_root_spec(config.playback.model_dump(), binding_id)
            aliases = body.get("url_parameters", config.strm.url_parameters)
            query = source_query(
                aliases,
                {
                    "file_id": leaf["id"],
                    "account": binding_id,
                    "file_name": leaf.get("name") or PurePosixPath(leaf["relative_path"]).name,
                    "share_code": credential.get("share_code"),
                    "password": credential.get("password") or credential.get("receive_code"),
                    "share_id": credential.get("share_id"),
                    "target_folder": target_root.removeprefix("path:"),
                },
            )
            password_key = aliases.get("password", DEFAULT_PARAMETERS["password"])
            private_hints = {password_key: query.pop(password_key)} if password_key in query else {}
            token_ref = await self.secrets.put(
                {"token": token, "url_query": query, "private_url_hints": private_hints}, purpose="playback_grant", owner_ref=sid, created_at_ms=now, tx=tx
            )
            content = (playback_url(base, sid, gid, token, query) + "\n").encode()
            leaf = {**leaf, "_strm_content_sha256": hashlib.sha256(content).hexdigest()}
            await tx.execute(
                """INSERT INTO mw_share_play_sources(source_id,binding_id,target_root_id,share_secret_ref,leaf_json,
                grant_id,token_hash,token_ref,base_url,output_root,relative_path,path_key,created_at_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    sid,
                    binding_id,
                    target_root,
                    share,
                    json.dumps(leaf),
                    gid,
                    hashlib.sha256(token.encode()).hexdigest(),
                    token_ref,
                    base,
                    root,
                    relative,
                    identity,
                    now,
                ),
            )
            items.append(view(await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=?", (sid,))))
        return 201, {"items": items}

    @staticmethod
    def _content(row, secret):
        return (playback_url(row["base_url"], row["source_id"], row["grant_id"], secret["token"], secret.get("url_query")) + "\n").encode()

    async def _publish(self, status, result, *, claim=None):
        for item in result["items"]:
            async with self.db.transaction() as tx:
                if claim is not None:
                    await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                row = await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=? AND revoked_at_ms IS NULL", (item["source_id"],))
                if row is None:
                    raise forbidden()
                secret = await self.secrets.get(row["token_ref"], purpose="playback_grant", owner_ref=row["source_id"], now_ms=self.jobs.clock(), tx=tx)
                task = asyncio.create_task(
                    asyncio.to_thread(publish_share_file, Path(row["output_root"]), row["relative_path"], self.roots, self._content(row, secret))
                )
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    await task
                    raise
        return status, result

    async def revoke(self, context, key, sid):
        async def command(tx):
            row = await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=?", (sid,))
            if row is None:
                raise MediaWorkflowError("NOT_FOUND", "分享播放授权不存在")
            if row["revoked_at_ms"] is None:
                now = self.jobs.clock()
                await self.secrets.revoke(row["token_ref"], purpose="playback_grant", owner_ref=sid, now_ms=now, tx=tx)
                await tx.execute("UPDATE mw_share_play_sources SET revoked_at_ms=?,path_key=? WHERE source_id=?", (now, "revoked:" + sid, sid))
            return 200, view(await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=?", (sid,)))

        receipt = await self.requests.execute(context.actor_key, "share-playback.revoke", key, {"source_id": sid}, command)
        async with self.db.transaction() as tx:
            row = await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=?", (sid,))
            await asyncio.to_thread(release_share_file, row, self.roots)
        return receipt

    async def reissue(self, context, key, sid):
        async def command(tx):
            row = await tx.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=?", (sid,))
            if row is None:
                raise MediaWorkflowError("NOT_FOUND", "分享播放来源不存在")
            account = await self.library.binding(row["binding_id"], tx=tx)
            secret = await self.secrets.get(row["share_secret_ref"], purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock(), tx=tx)
            if (
                account.state != "verified"
                or secret.get("provider", "pan115") != account.provider_id
                or secret.get("binding_id", account.binding_id) != account.binding_id
            ):
                raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "分享来源不能使用当前网盘账号重签")
            await asyncio.to_thread(release_share_file, row, self.roots)
            now = self.jobs.clock()
            if row["revoked_at_ms"] is None:
                await self.secrets.revoke(row["token_ref"], purpose="playback_grant", owner_ref=sid, now_ms=now, tx=tx)
            await tx.execute(
                "UPDATE mw_share_play_sources SET revoked_at_ms=coalesce(revoked_at_ms,?),path_key=? WHERE source_id=?", (now, "revoked:" + sid, sid)
            )
            body = {field: row[field] for field in ("target_root_id", "base_url", "output_root")}
            return await self._create_sources(tx, body, account.binding_id, row["share_secret_ref"], [json.loads(row["leaf_json"])])

        return await self._publish(*await self.requests.execute(context.actor_key, "share-playback.reissue", key, {"source_id": sid}, command))

    async def resolve(self, sid, gid, token, user_agent):
        row = await self.db.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=? AND grant_id=? AND revoked_at_ms IS NULL", (sid, gid))
        matched = hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), row["token_hash"] if row else "0" * 64)
        if not row or not matched:
            raise forbidden()
        binding = row["binding_id"]
        credential = await self.secrets.get(row["share_secret_ref"], purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock())
        leaf = {key: value for key, value in json.loads(row["leaf_json"]).items() if not key.startswith("_strm_")}
        await self.drive.verify_binding(binding)
        provider = credential.get("provider", "pan115")
        try:
            if provider == "cloud189":
                direct_leaf = leaf
                source = credential
                if "md5" not in leaf:
                    manifest = await self.drive.cloud189_share_manifest(binding, credential)
                    observed = [item for item in manifest["entries"] if item["id"] == leaf["id"] and item["size"] == leaf["size"]]
                    if len(observed) != 1:
                        raise MediaWorkflowError("PLAN_STALE", "天翼云分享文件身份或大小与签发时不符")
                    direct_leaf = observed[0]
                    full = PurePosixPath(direct_leaf["relative_path"]).parts
                    relative = PurePosixPath(leaf["relative_path"]).parts
                    if full[-len(relative) :] != relative or leaf["parent_id"] != "0" and direct_leaf["parent_id"] != leaf["parent_id"]:
                        raise MediaWorkflowError("PLAN_STALE", "天翼云分享源文件的位置已变化")
                    source = {**credential, "share_id": manifest["share_id"]}
                return await self.drive.resolve_cloud189_share(binding, source, direct_leaf, user_agent), None
            if provider == "pan115":
                direct = getattr(self.drive, "resolve_share_playback", None)
                if direct is not None:
                    return await direct(binding, credential, leaf["id"], user_agent), None
        except MediaWorkflowError as exc:
            if exc.code not in {"ACTION_NOT_SUPPORTED", "PLAYBACK_UNAVAILABLE", "UPSTREAM_ERROR"}:
                raise
        normalized = {
            **leaf,
            "entry_key": leaf.get("entry_key") or sid,
            "name": leaf.get("name") or PurePosixPath(leaf["relative_path"]).name,
            "parent_id": leaf.get("parent_id") or "0",
            "sha1": leaf.get("sha1"),
        }
        payload = {"source_id": sid, "provider": provider, "leaf": normalized, "share_secret_ref": row["share_secret_ref"]}
        entry, lease = await self.copies.get_copy("share:" + sid, binding, row["target_root_id"], payload, session="")
        try:
            target = await self.drive.resolve_playback(binding, entry["file_id"], user_agent)
        except BaseException:
            await self.db.execute("DELETE FROM mw_play_leases WHERE lease_id=?", (lease,))
            raise
        return target, lease

    async def recent_receives(self, binding_id, cursor, limit):
        args = []
        where = ["c.identity_json IS NOT NULL", "c.origin_key='share:' || s.source_id"]
        if binding_id:
            where.append("c.binding_id=?")
            args.append(binding_id)
        if cursor:
            try:
                scope, stamp, copy_id = json.loads(urlsafe_b64decode(cursor.encode("ascii")))
                if scope != binding_id or type(stamp) is not int or not 0 <= stamp < 2**63 or not isinstance(copy_id, str):
                    raise ValueError
            except (ValueError, TypeError, UnicodeError, binascii.Error):
                raise MediaWorkflowError("INVALID_CURSOR", "最近接收游标无效") from None
            where.append("(c.touched_at_ms,c.copy_id)<(?,?)")
            args.extend((stamp, copy_id))
        rows = await self.db.fetchall(
            """SELECT c.copy_id,c.binding_id,s.source_id,c.state,c.touched_at_ms,c.identity_json FROM mw_play_copies c JOIN mw_share_play_sources s
               ON s.binding_id=c.binding_id WHERE """
            + " AND ".join(where)
            + " ORDER BY c.touched_at_ms DESC,c.copy_id DESC LIMIT ?",
            (*args, limit + 1),
        )
        items = []
        for row in rows[:limit]:
            entry = json.loads(row["identity_json"])
            items.append(
                {
                    **{k: row[k] for k in ("copy_id", "binding_id", "source_id", "state", "touched_at_ms")},
                    **{k: entry.get(k) for k in ("file_id", "name", "size")},
                }
            )
        following = (
            urlsafe_b64encode(json.dumps([binding_id, rows[limit - 1]["touched_at_ms"], rows[limit - 1]["copy_id"]]).encode()).decode()
            if len(rows) > limit
            else None
        )
        return {"items": items, "next_cursor": following}
