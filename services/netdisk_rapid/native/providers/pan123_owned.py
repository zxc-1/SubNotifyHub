from __future__ import annotations

from collections.abc import Mapping

from services.netdisk_rapid.errors import NetdiskRapidError

from .wire import nested_data, request_json, require_mapping


class Pan123OwnedDownloadMixin:
    """Use the authenticated account only for an exact original share-file ID."""

    async def _owned_download_payload(self, source, file_id, credential):
        if credential is None or not file_id.isdigit() or not source.get("name") or not source.get("etag"):
            return None
        for page in range(1, 21):
            raw = await request_json(
                self.transport,
                "GET",
                "https://yun.123pan.com/api/file/list/new",
                headers=self._headers(credential),
                params=self._signed_query(
                    "/api/file/list/new",
                    {
                        "driveId": "0",
                        "limit": "100",
                        "next": "0",
                        "orderBy": "file_id",
                        "orderDirection": "desc",
                        "parentFileId": "0",
                        "trashed": "false",
                        "SearchData": source["name"],
                        "Page": str(page),
                        "event": "homeListFile",
                        "operateType": "4",
                    },
                ),
                provider=self.provider_name,
                credential=credential,
            )
            payload = require_mapping(raw, self.provider_name)
            data = nested_data(payload, self.provider_name)
            items = data.get("InfoList")
            if payload.get("code") not in (0, "0") or not isinstance(items, list):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan authenticated file lookup was rejected")
            matches = [item for item in items if _matches_owned_file(item, source, file_id)]
            if len(matches) > 1:
                raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "123pan authenticated original file is ambiguous")
            if matches:
                item = matches[0]
                return require_mapping(
                    await request_json(
                        self.transport,
                        "POST",
                        "https://yun.123pan.com/api/file/download_info",
                        headers=self._headers(credential),
                        params=self._signed_query("/api/file/download_info", {}),
                        json={
                            "driveId": 0,
                            "etag": item["Etag"],
                            "fileId": int(file_id),
                            "fileName": item["FileName"],
                            "s3keyFlag": item["S3KeyFlag"],
                            "size": item["Size"],
                            "type": 0,
                        },
                        provider=self.provider_name,
                        credential=credential,
                    ),
                    self.provider_name,
                )
            if len(items) < 100 or data.get("Next") in (-1, "-1"):
                return None
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan authenticated original lookup remains incomplete")


def _matches_owned_file(item, source, file_id):
    return (
        isinstance(item, Mapping)
        and str(item.get("FileId")) == file_id
        and item.get("FileName") == source["name"]
        and str(item.get("Size")) == str(source["size"])
        and str(item.get("Etag") or "").upper() == str(source["etag"]).upper()
        and str(item.get("S3KeyFlag")) == str(source.get("s3key_flag"))
        and item.get("Type") in (0, "0")
        and item.get("Trashed") not in (True, 1, "1", "true")
    )
