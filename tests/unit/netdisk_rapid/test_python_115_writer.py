from __future__ import annotations

import hashlib
from dataclasses import replace
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import HashBundle, RapidUploadResult
from services.netdisk_rapid.native.content import ResolvedNativeSource, TargetWriteResult, UploadCheckpoint
from services.netdisk_rapid.native.spool import SpoolReady
from services.netdisk_rapid.runtime_factory import _load_pan115_metadata
from services.netdisk_rapid.targets.pan115 import Pan115UploadWriter

pytestmark = pytest.mark.asyncio


def source(tmp_path, data=b"synthetic original"):
    path = tmp_path / "source.ready"
    path.write_bytes(data)
    sha1 = hashlib.sha1(data).hexdigest().upper()
    return ResolvedNativeSource("pan123", "original", "original.bin", len(data), HashBundle(sha1=sha1), SpoolReady(path, len(data), sha1))


@pytest.mark.parametrize(
    "payload",
    [
        {"state": False, "reuse": True, "fileid": "123"},
        {"state": True, "errno": 99, "data": {"file_id": "123"}},
        {"state": True, "data": {"state": False, "file_id": "123"}},
    ],
)
async def test_upload_receipt_failure_cannot_become_success(tmp_path, payload, monkeypatch):
    import p115oss.api

    monkeypatch.setattr(
        p115oss.api,
        "upload_token",
        lambda **kwargs: {"StatusCode": 200, "AccessKeyId": "synthetic", "AccessKeySecret": "synthetic", "SecurityToken": "synthetic"},
    )
    sdk = SimpleNamespace(
        upload_file_init=lambda *args, **kwargs: {"state": True, "status": 1, "callback": {"callback": "opaque"}}, upload_file=lambda *args, **kwargs: payload
    )
    writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=sdk)
    with pytest.raises(NetdiskRapidError) as error:
        await writer.upload(source(tmp_path), "100", None, None, checkpoint_sink=lambda _: None)
    assert error.value.code == "TARGET_UPLOAD_RESPONSE_INVALID"


async def test_writer_verifies_target_parent_directory(tmp_path):
    expected = source(tmp_path)
    metadata = {"file_id": "123", "name": expected.name, "size": expected.size, "sha1": expected.hashes.sha1, "parent_id": "wrong"}
    writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=None, metadata_loader=lambda _: metadata)
    result = TargetWriteResult(True, "123", expected.name, expected.size, expected.hashes.sha1, target_cid="100")
    assert await writer.verify(result, expected) is False
    metadata["parent_id"] = "100"
    assert await writer.verify(result, expected) is True


@pytest.mark.parametrize("via_sdk", [False, True], ids=["writer", "sdk"])
@pytest.mark.parametrize(
    ("parent_fields", "verified"),
    [
        ({"parent_id": 0}, True),
        ({"cid": 0}, True),
        ({"pid": 0}, True),
        ({"parent_id": "0", "cid": 0, "pid": "0"}, True),
        ({}, False),
        ({"parent_id": False}, False),
        ({"cid": "100"}, False),
        ({"parent_id": "0", "cid": "100"}, False),
        ({"parent_id": 0, "cid": "100"}, False),
    ],
)
async def test_root_directory_zero_requires_consistent_target_metadata(tmp_path, via_sdk, parent_fields, verified):
    expected = source(tmp_path)
    metadata = {"file_id": "123", "name": expected.name, "size": expected.size, "sha1": expected.hashes.sha1, **parent_fields}
    result = TargetWriteResult(True, "123", expected.name, expected.size, expected.hashes.sha1, target_cid="0")
    if via_sdk:
        sdk = SimpleNamespace(fs_file=lambda fid, **kw: {"state": True, "data": [metadata]})
        writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=sdk, metadata_loader=lambda fid: _load_pan115_metadata(sdk, fid))
    else:
        writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=None, metadata_loader=lambda fid: metadata)
    assert (await writer.verify(result, expected)) is verified


async def test_preid_is_sha1_of_first_128_kib(tmp_path):
    expected = source(tmp_path, b"a" * (128 * 1024) + b"b" * 12)
    requests = []

    async def rapid_upload(request, reader):
        requests.append(request)
        return RapidUploadResult(True, "123", 2, True)

    writer = Pan115UploadWriter(rapid_strategy=SimpleNamespace(rapid_upload=rapid_upload), sdk_client=None)
    result = await writer.rapid(expected, "100")
    assert result.success and result.reused
    assert requests[0].preid.upper() == hashlib.sha1(b"a" * (128 * 1024)).hexdigest().upper()
    assert requests[0].target_cid == "100"


async def test_non_range_content_uses_known_preid_without_full_download(tmp_path):
    expected = source(tmp_path)
    preid = expected.hashes.sha1

    class NoRange:
        supports_range = False
        size = expected.size

        async def iter_bytes(self, offset=0):
            raise AssertionError("known hash must not trigger full download")
            yield b""

    async def rapid_upload(request, reader):
        assert request.preid.upper() == preid
        assert reader is None
        return RapidUploadResult(True, "123", 2, True)

    expected = replace(expected, hashes=HashBundle(sha1=preid, provider_hash={"preid": preid}), content=NoRange())
    writer = Pan115UploadWriter(rapid_strategy=SimpleNamespace(rapid_upload=rapid_upload), sdk_client=None)
    assert (await writer.rapid(expected, "100")).success is True


async def test_oss_upload_id_is_persisted_before_any_part_and_reused(tmp_path, monkeypatch):
    import p115oss.api as api
    import p115oss.oss as oss

    expected = source(tmp_path)
    checkpoints = []
    operations = []
    sdk = SimpleNamespace(
        upload_file_init=lambda *args, **kwargs: {
            "state": True,
            "status": 1,
            "data": {
                "callback": {"callback": "opaque", "callback_var": "opaque"},
                "object": "synthetic-object",
                "bucket": "fhnfile",
            },
        }
    )
    monkeypatch.setattr(
        api, "upload_token", lambda **kwargs: {"StatusCode": 200, "AccessKeyId": "synthetic", "AccessKeySecret": "synthetic", "SecurityToken": "synthetic"}
    )
    monkeypatch.setattr(oss, "oss_multipart_upload_init", lambda *args, **kwargs: operations.append("init") or "upload-1")

    async def parts(*args, **kwargs):
        operations.append("list")
        if False:
            yield {}

    async def upload_parts(key, *, upload_id, file, **kwargs):
        assert key == "synthetic-object" and upload_id == "upload-1"
        assert checkpoints[-1].upload_id == "upload-1"
        assert file.read() == b"synthetic original"
        operations.append("upload")

        yield {"PartNumber": 1, "Size": expected.size, "ETag": "synthetic"}

    async def complete(*args, **kwargs):
        assert checkpoints[-1].completion_requested is True
        return {"state": True, "data": {"file_id": "123"}}

    monkeypatch.setattr(oss, "oss_multipart_part_iter", parts)
    monkeypatch.setattr(oss, "oss_multipart_upload_part_iter", upload_parts)
    monkeypatch.setattr(oss, "oss_multipart_upload_complete", complete)
    writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=sdk)
    result = await writer.upload(expected, "100", None, None, checkpoint_sink=checkpoints.append)
    assert result.success and operations == ["init", "upload"]
    completed = checkpoints[-1]
    assert (completed.receipt_name, completed.receipt_size, completed.receipt_sha1, completed.target_cid) == (
        expected.name,
        expected.size,
        expected.hashes.sha1,
        "100",
    )
    assert completed.receipt_reused is False
    await writer.upload(expected, "100", replace(checkpoints[-1], target_file_id=None, completion_requested=False), None, checkpoint_sink=checkpoints.append)
    assert operations == ["init", "upload", "list", "upload"]


async def test_upload_init_hash_reuse_persists_complete_receipt_before_return(tmp_path):
    expected = source(tmp_path)
    checkpoints = []
    sdk = SimpleNamespace(upload_file_init=lambda *args, **kwargs: {"state": True, "status": 2, "reuse": True, "file_id": "123"})
    writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=sdk)
    result = await writer.upload(expected, "100", None, None, checkpoint_sink=checkpoints.append)
    assert result.success and result.reused
    assert len(checkpoints) == 1
    assert checkpoints[0].target_file_id == "123"
    assert checkpoints[0].receipt_sha1 == expected.hashes.sha1
    assert checkpoints[0].target_cid == "100"
    assert checkpoints[0].receipt_reused is True


@pytest.mark.parametrize("lost_receipt", [False, True])
async def test_zero_byte_ordinary_oss_upload_uses_one_put_and_protects_receipt(tmp_path, monkeypatch, lost_receipt):
    import p115oss.api as api
    import p115oss.oss as oss

    expected = source(tmp_path, b"")
    checkpoints, calls = [], []
    sdk = SimpleNamespace(
        upload_file_init=lambda *args, **kwargs: {
            "state": True,
            "status": 1,
            "data": {"callback": {"callback": "opaque", "callback_var": "opaque"}, "object": "empty-object", "bucket": "fhnfile"},
        }
    )
    monkeypatch.setattr(
        api, "upload_token", lambda **kwargs: {"StatusCode": 200, "AccessKeyId": "synthetic", "AccessKeySecret": "synthetic", "SecurityToken": "synthetic"}
    )

    def multipart_unavailable(*args, **kwargs):
        raise AssertionError("empty file must not complete an empty multipart upload")

    async def put(key, *, file, callback, **kwargs):
        assert key == "empty-object" and file.read() == b""
        assert callback == {"callback": "opaque", "callback_var": "opaque"}
        assert checkpoints[-1].completion_requested is True
        calls.append("put")
        if lost_receipt:
            raise OSError("synthetic lost receipt after server accepted the object")
        return {"state": True, "data": {"file_id": "123"}}

    monkeypatch.setattr(oss, "oss_upload", put)
    monkeypatch.setattr(oss, "oss_multipart_upload_init", multipart_unavailable)
    monkeypatch.setattr(oss, "oss_multipart_upload_complete", multipart_unavailable)
    writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=sdk)
    if lost_receipt:
        with pytest.raises(NetdiskRapidError, match="TARGET_UPLOAD_OUTCOME_UNKNOWN"):
            await writer.upload(expected, "100", None, None, checkpoint_sink=checkpoints.append)
        with pytest.raises(NetdiskRapidError, match="TARGET_UPLOAD_OUTCOME_UNKNOWN"):
            await writer.upload(expected, "100", checkpoints[-1], None, checkpoint_sink=checkpoints.append)
    else:
        result = await writer.upload(expected, "100", None, None, checkpoint_sink=checkpoints.append)
        assert result.success and result.reused is False
        assert checkpoints[-1].target_file_id == "123" and checkpoints[-1].receipt_size == 0
        await writer.upload(expected, "100", checkpoints[-1], None, checkpoint_sink=checkpoints.append)
    assert calls == ["put"]


async def test_known_large_sha1_without_preid_or_range_attempts_sdk_without_full_read(tmp_path):
    expected = source(tmp_path, b"a" * (128 * 1024 + 1))
    calls = []

    class NoRange:
        supports_range = False
        size = expected.size

        async def iter_bytes(self, offset=0):
            raise AssertionError("known SHA1 cannot read full content to attempt rapid")
            yield b""

    async def rapid_upload(request, reader):
        calls.append(request)
        assert reader is None
        return RapidUploadResult(True, "123", 2, True)

    expected = replace(expected, content=NoRange())
    writer = Pan115UploadWriter(rapid_strategy=SimpleNamespace(rapid_upload=rapid_upload), sdk_client=None)
    assert (await writer.rapid(expected, "100")).success is True
    assert len(calls) == 1 and calls[0].full_sha1 == expected.hashes.sha1


async def test_oss_lost_completion_receipt_never_replays_completion(tmp_path, monkeypatch):
    import p115oss.api as api
    import p115oss.oss as oss

    expected = source(tmp_path)
    saved, calls = [], []
    initial = UploadCheckpoint("upload-1", {"callback": "opaque", "callback_var": "opaque"}, object_key="original-object")
    monkeypatch.setattr(
        api, "upload_token", lambda **kwargs: {"StatusCode": 200, "AccessKeyId": "synthetic", "AccessKeySecret": "synthetic", "SecurityToken": "synthetic"}
    )

    async def listed(*args, **kwargs):
        calls.append("list")
        yield {"PartNumber": 1, "Size": expected.size, "ETag": "synthetic"}

    async def completed(*args, **kwargs):
        calls.append("complete")
        raise OSError("synthetic lost callback")

    async def upload_parts(*args, **kwargs):
        calls.append("part")
        if False:
            yield {}

    async def combined(*args, **kwargs):
        return await completed(*args, **kwargs)

    monkeypatch.setattr(oss, "oss_multipart_part_iter", listed)
    monkeypatch.setattr(oss, "oss_multipart_upload_part_iter", upload_parts)
    monkeypatch.setattr(oss, "oss_multipart_upload_complete", completed)
    monkeypatch.setattr(oss, "oss_multipart_upload", combined)
    writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=None)
    with pytest.raises(NetdiskRapidError) as error:
        await writer.upload(expected, "100", initial, None, checkpoint_sink=saved.append)
    assert error.value.code == "TARGET_UPLOAD_OUTCOME_UNKNOWN"
    assert saved[-1].completion_requested is True
    with pytest.raises(NetdiskRapidError, match="TARGET_UPLOAD_OUTCOME_UNKNOWN"):
        await writer.upload(expected, "100", saved[-1], None, checkpoint_sink=saved.append)
    assert calls == ["list", "complete"]


async def test_oss_resume_uploads_only_unfinished_parts_before_complete(tmp_path, monkeypatch):
    import p115oss.api as api
    import p115oss.oss as oss

    expected = source(tmp_path, b"a" * (100 * 1024) + b"b" * 8)
    checkpoints, calls = [], []
    initial = UploadCheckpoint("upload-1", {"callback": "opaque", "callback_var": "opaque"}, object_key="original-object", part_size=100 * 1024)
    monkeypatch.setattr(
        api, "upload_token", lambda **kwargs: {"StatusCode": 200, "AccessKeyId": "synthetic", "AccessKeySecret": "synthetic", "SecurityToken": "synthetic"}
    )

    async def listed(*args, **kwargs):
        calls.append("list")
        yield {"PartNumber": 1, "Size": 100 * 1024, "ETag": "first"}

    async def upload_parts(key, *, file, part_number_start, **kwargs):
        assert file.read() == b"b" * 8
        assert part_number_start == 2
        calls.append("part-2")
        yield {"PartNumber": 2, "Size": 8, "ETag": "second"}

    async def complete(key, *, parts, **kwargs):
        assert checkpoints[-1].completion_requested is True
        assert [part["PartNumber"] for part in parts] == [1, 2]
        calls.append("complete")
        return {"state": True, "data": {"file_id": "123"}}

    monkeypatch.setattr(oss, "oss_multipart_part_iter", listed)
    monkeypatch.setattr(oss, "oss_multipart_upload_part_iter", upload_parts)
    monkeypatch.setattr(oss, "oss_multipart_upload_complete", complete)
    writer = Pan115UploadWriter(rapid_strategy=None, sdk_client=None)
    result = await writer.upload(expected, "100", initial, None, checkpoint_sink=checkpoints.append)
    assert result.success and calls == ["list", "part-2", "complete"]
