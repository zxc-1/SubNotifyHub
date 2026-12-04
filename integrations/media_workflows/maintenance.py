"""Bound provider operations and real Emby poster generation for maintenance jobs."""

import asyncio
import base64
import hashlib
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageOps

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.accounts import AccountDrives
from services.media_workflows.emby_remote import valid_id


def _failure(code="UPSTREAM_ERROR"):
    return MediaWorkflowError(code, "维护请求尚未获得可验证结果")


def _poster(images, title):
    canvas = Image.new("RGB", (1920, 1080), (24, 30, 42))
    tiles = images[:9]
    for index, image in enumerate(tiles):
        tile = ImageOps.fit(image.convert("RGB"), (600, 280))
        canvas.paste(tile, (40 + index % 3 * 620, 30 + index // 3 * 295))
    draw = ImageDraw.Draw(canvas)
    font = None
    for path in (
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(path).is_file():
            font = ImageFont.truetype(path, 64)
            break
    font = font or ImageFont.load_default(size=64)
    draw.text((42, 950), title[:80], fill="white", font=font)
    data = BytesIO()
    canvas.save(data, format="PNG")
    return data.getvalue()


class MaintenanceAdapter:
    def __init__(self, db, drive, emby_servers, *, http=None):
        self.db, self.drive, self.emby = db, drive, emby_servers
        self.http = http

    async def _http(self):
        if self.http is not None:
            return self.http
        from core.http import get_http_client

        return await get_http_client()

    async def _emby_identity(self, target):
        """Return the integration Emby URL and key after proving they still reach the planned server."""
        row = await self.emby.row(target["server_id"])
        if not row["enabled"] or row["revision"] != target["revision"]:
            raise _failure("ACCOUNT_IDENTITY_CHANGED")
        try:
            endpoint = self.emby.endpoint()
        except MediaWorkflowError:
            raise _failure("ACCOUNT_IDENTITY_CHANGED") from None
        result = await self._emby_request(endpoint.url, endpoint.api_key, "GET", "/System/Info")
        if not isinstance(result, dict) or result.get("Id") != target["server_id"]:
            raise _failure("ACCOUNT_IDENTITY_CHANGED")
        return endpoint.url, endpoint.api_key

    async def _emby_request(self, url, key, method, path, *, binary=False, **kwargs):
        client = await self._http()
        try:
            response = await client.request(
                method, url.rstrip("/") + path, headers={"X-Emby-Token": key, **kwargs.pop("headers", {})}, follow_redirects=False, timeout=30, **kwargs
            )
            try:
                if response.status_code >= 400 or 300 <= response.status_code < 400:
                    raise _failure("OPERATION_OUTCOME_UNKNOWN" if method == "POST" else "UPSTREAM_ERROR")
                if method == "POST":
                    return {"accepted": True}
                if binary:
                    if len(response.content) > 16 * 1024 * 1024:
                        raise _failure()
                    return response.content
                return response.json()
            finally:
                await response.aclose()
        except (httpx.HTTPError, ValueError):
            raise _failure("OPERATION_OUTCOME_UNKNOWN" if method == "POST" else "UPSTREAM_ERROR") from None

    async def _prepare_server(self, target, job_id):
        url, key = await self._emby_identity(target)
        libraries = await self._emby_request(url, key, "GET", "/Library/MediaFolders")
        if not isinstance(libraries, dict) or not isinstance(libraries.get("Items"), list):
            raise _failure()
        operations, identities = [], set()
        for library in libraries["Items"]:
            identifier, name = library.get("Id"), library.get("Name")
            if not valid_id(identifier) or identifier in identities or not isinstance(name, str) or not name:
                raise _failure()
            identities.add(identifier)
            result = await self._emby_request(
                url,
                key,
                "GET",
                "/Items",
                params={
                    "ParentId": identifier,
                    "Recursive": "true",
                    "IncludeItemTypes": "Movie,Series,BoxSet,MusicAlbum",
                    "Fields": "ImageTags",
                    "SortBy": "SortName",
                    "Limit": 50,
                },
            )
            if not isinstance(result, dict) or not isinstance(result.get("Items"), list):
                raise _failure()
            images = []
            for item in result["Items"]:
                if len(images) == 9:
                    break
                item_id = item.get("Id")
                if not valid_id(item_id) or not isinstance(item.get("ImageTags"), dict) or not item["ImageTags"].get("Primary"):
                    continue
                content = await self._emby_request(
                    url, key, "GET", "/Items/" + item_id + "/Images/Primary", binary=True, params={"MaxWidth": 600, "MaxHeight": 900}
                )
                try:
                    with Image.open(BytesIO(content)) as image:
                        if image.width * image.height > 25_000_000:
                            raise ValueError
                        images.append(image.convert("RGB"))
                except (OSError, ValueError, Image.DecompressionBombError):
                    raise _failure() from None
            operation = {**target, "operation": "poster", "library_id": identifier, "name": target["name"] + " / " + name}
            if not images:
                operations.append({**operation, "prepare_error": "EMBY_POSTER_IMAGES_UNAVAILABLE"})
                continue
            contents = await asyncio.to_thread(_poster, images, name)
            for image in images:
                image.close()
            digest = hashlib.sha256(contents).hexdigest()
            asset_id = uuid4().hex
            await self.db.execute(
                "INSERT INTO mw_maintenance_assets(asset_id,job_id,content,content_sha256) VALUES(?,?,?,?)", (asset_id, job_id, contents, digest)
            )
            operations.append({**operation, "asset_id": asset_id, "content_sha256": digest})
        return operations

    async def prepare(self, kind, targets, *, job_id):
        operations = []
        for target in targets:
            try:
                if kind == "library_poster_refresh":
                    operations.extend(await self._prepare_server(target, job_id))
                else:
                    await self._binding_identity(target)
                    operations.append({**target, "operation": "recycle"})
            except MediaWorkflowError as exc:
                operations.append({**target, "operation": "prepare_failed", "prepare_error": exc.code})
        return operations

    async def _binding_identity(self, target):
        row = await self.db.fetchone("SELECT principal_digest,provider_id,credential_ref,state FROM mw_bindings WHERE binding_id=?", (target["binding_id"],))
        if not row or row["state"] != "verified" or any(row[key] != target[key] for key in ("principal_digest", "provider_id", "credential_ref")):
            raise _failure("ACCOUNT_IDENTITY_CHANGED")

    @asynccontextmanager
    async def _account(self, target):
        await self._binding_identity(target)
        binding = target["binding_id"]
        if isinstance(self.drive, AccountDrives):
            async with self.drive._locks.setdefault(binding, asyncio.Lock()):
                drive = await self.drive._drive(binding)
                observed = await drive.verify_binding(binding)
                if observed != target["principal_digest"]:
                    raise _failure("ACCOUNT_IDENTITY_CHANGED")
                await self._binding_identity(target)
                yield drive
        else:
            observed = await self.drive.verify_binding(binding)
            if observed != target["principal_digest"]:
                raise _failure("ACCOUNT_IDENTITY_CHANGED")
            await self._binding_identity(target)
            yield self.drive

    async def dispatch(self, operation, *, password=None):
        if operation["operation"] == "poster":
            url, key = await self._emby_identity(operation)
            asset = await self.db.fetchone("SELECT content,content_sha256 FROM mw_maintenance_assets WHERE asset_id=?", (operation["asset_id"],))
            if (
                not asset
                or asset["content_sha256"] != operation["content_sha256"]
                or hashlib.sha256(asset["content"]).hexdigest() != operation["content_sha256"]
            ):
                raise _failure("PLAN_STALE")
            await self._emby_request(
                url,
                key,
                "POST",
                "/Items/" + operation["library_id"] + "/Images/Primary",
                content=base64.b64encode(asset["content"]),
                headers={"Content-Type": "image/png"},
            )
            return {"accepted": True}
        async with self._account(operation) as drive:
            if operation["provider_id"] == "pan115":
                async with drive._lock:
                    _, client = await drive._bound(operation["binding_id"], force=True)
                    try:
                        await drive._request(client, "recyclebin_clean2", {}, password=password or "", write=True)
                    except MediaWorkflowError:
                        raise _failure("OPERATION_OUTCOME_UNKNOWN") from None
                return {"accepted": True}
            if operation["provider_id"] == "cloud189":
                async with drive._write_lock:
                    result = await drive._signed(
                        "POST", "/batch/createBatchTask.action", data={"type": "EMPTY_RECYCLE", "taskInfos": "[]", "targetFolderId": ""}, write=True
                    )
                task_id = result.get("taskId")
                if not isinstance(task_id, (str, int)) or not str(task_id) or not valid_id(str(task_id)):
                    raise _failure("OPERATION_OUTCOME_UNKNOWN")
                return {"task_id": str(task_id)}
        raise _failure("ACTION_NOT_SUPPORTED")

    async def verify(self, operation, token):
        if operation["operation"] == "poster":
            url, key = await self._emby_identity(operation)
            content = await self._emby_request(url, key, "GET", "/Items/" + operation["library_id"] + "/Images/Primary", binary=True)
            return "confirmed" if hashlib.sha256(content).hexdigest() == operation["content_sha256"] else "unknown"
        async with self._account(operation) as drive:
            if operation["provider_id"] == "pan115":
                async with drive._lock:
                    _, client = await drive._bound(operation["binding_id"])
                    response = await drive._request(client, "recyclebin_list", {"offset": 0, "limit": 1})
                count = response.get("count", response.get("total"))
                rows = response.get("data")
                if str(count) == "0" and rows in ([], {}):
                    return "confirmed"
                return "unknown"
            if token and token.get("task_id"):
                result = await drive._signed("POST", "/batch/checkBatchTask.action", data={"type": "EMPTY_RECYCLE", "taskId": token["task_id"]})
                status = result.get("taskStatus")
                if status in (4, "4") and result.get("failedCount", 0) in (0, "0"):
                    return "confirmed"
                if status in (1, "1", 3, "3"):
                    return "pending"
        return "unknown"
