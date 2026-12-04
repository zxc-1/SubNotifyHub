import asyncio
import os
import stat
import subprocess
import sys

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.stores.jobs import JobStore
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture

strm_db = _strm_fixture  # noqa: F811

pytestmark = pytest.mark.asyncio


async def setup_writer(strm_db, root, dedupe="one"):
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.writer import ArtifactWriter

    db, _, _ = strm_db
    jobs = JobStore(db)
    store = StrmStore(db)
    profile = await store.create(
        StrmProfile(name="Movies", binding_id="binding", cloud_root_id="root", output_root=str(root), base_url="https://media.example.test")
    )
    claim = await new_claim(jobs, profile["profile_id"], dedupe)
    return store, ArtifactWriter(db, jobs, (root,)), claim, profile


async def new_claim(jobs, profile_id, dedupe):
    context = CommandContext("admin:test", "admin_api", dedupe, "t", "native:test")
    await jobs.create(JobCommand("strm.generate", profile_id, dedupe, {}, 1, "library:default", context))
    return await jobs.claim(dedupe, jobs.clock(), 60000)


async def test_same_content_multiple_writers_share_artifact(strm_db, tmp_path):
    store, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    second_claim = await new_claim(writer.jobs, profile["profile_id"], "concurrent")
    first, second = await asyncio.gather(
        writer.write(claim, profile, "file", "Film.strm", b"url"),
        writer.write(second_claim, profile, "file", "Film.strm", b"url"),
    )
    assert first["artifact_id"] == second["artifact_id"]
    assert (await store.list_artifacts())["total"] == 1
    assert (tmp_path / "Film.strm").read_bytes() == b"url"


async def test_same_basename_and_unmanaged_files_are_preserved(strm_db, tmp_path):
    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    (tmp_path / "handmade.STRM").write_bytes(b"unmanaged")
    await writer.write(claim, profile, "file", "Film.strm", b"url")
    for file_id, path in [("file", "HandMade.strm"), ("second", "film.strm")]:
        with pytest.raises(MediaWorkflowError) as error:
            await writer.write(claim, profile, file_id, path, b"new")
        assert error.value.code == "PATH_CONFLICT"
    assert (tmp_path / "Film.strm").read_bytes() == b"url"
    assert (tmp_path / "handmade.STRM").read_bytes() == b"unmanaged"


async def test_fsynced_file_is_adopted_after_database_confirmation_fails(strm_db, tmp_path, monkeypatch):
    from services.media_workflows.strm.writer import ArtifactWriter

    store, writer, claim, profile = await setup_writer(strm_db, tmp_path)

    async def crash(*args, **kwargs):
        raise RuntimeError("simulated process loss")

    monkeypatch.setattr(writer, "_confirm", crash)
    with pytest.raises(RuntimeError, match="simulated process loss"):
        await writer.write(claim, profile, "file", "Film.strm", b"url")
    assert (tmp_path / "Film.strm").read_bytes() == b"url"

    _, _, db_path = strm_db
    reopened = await Db.open(db_path)
    try:
        restarted = ArtifactWriter(reopened, JobStore(reopened), (tmp_path,))
        pending = (await restarted.jobs.get(claim.job_id))["effects"]
        assert (pending.get("committed_artifacts"), pending["unknown_operations"]) == (0, 1)
        result = await restarted.write(claim, profile, "file", "Film.strm", b"url")
        confirmed = (await restarted.jobs.get(claim.job_id))["effects"]
        assert (confirmed["committed_artifacts"], confirmed["unknown_operations"]) == (1, 0)
    finally:
        await reopened.close()
    assert (await store.lookup_playback(result["artifact_id"]))["file_id"] == "file"
    assert (await store.list_artifacts())["total"] == 1


async def test_relocation_preserves_identity_and_leaves_edited_old_path(strm_db, tmp_path, monkeypatch):
    store, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    first = await writer.write(claim, profile, "file", "S01/A.strm", b"url")
    finish = writer._finish

    async def edit_after_switch(*args, **kwargs):
        (tmp_path / "S01/A.strm").write_bytes(b"edited")
        return await finish(*args, **kwargs)

    monkeypatch.setattr(writer, "_finish", edit_after_switch)
    second = await writer.write(claim, profile, "file", "S02/B.strm", b"url")
    assert first["artifact_id"] == second["artifact_id"]
    assert (await store.list_artifacts())["total"] == 1
    assert (tmp_path / "S02/B.strm").read_bytes() == b"url"
    assert (tmp_path / "S01/A.strm").read_bytes() == b"edited"


async def test_cannot_repair_an_externally_replaced_artifact(strm_db, tmp_path):
    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    await writer.write(claim, profile, "file", "Film.strm", b"url")
    (tmp_path / "Film.strm").write_bytes(b"external")
    with pytest.raises(MediaWorkflowError) as error:
        await writer.write(claim, profile, "file", "Film.strm", b"new")
    assert error.value.code == "PATH_CONFLICT"
    assert (tmp_path / "Film.strm").read_bytes() == b"external"


async def test_relocation_recovers_after_mapping_switch_with_old_path_still_present(strm_db, tmp_path, monkeypatch):
    from services.media_workflows.strm.writer import ArtifactWriter

    store, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    old = await writer.write(claim, profile, "file", "S01/A.strm", b"url")

    async def crash(*args, **kwargs):
        raise RuntimeError("before old path removal")

    monkeypatch.setattr(writer, "_finish", crash)
    with pytest.raises(RuntimeError, match="before old path removal"):
        await writer.write(claim, profile, "file", "S02/B.strm", b"url")
    assert (await store.get_artifact(old["artifact_id"]))["relative_path"] == "S02/B.strm"
    assert (tmp_path / "S01/A.strm").read_bytes() == b"url"

    _, _, db_path = strm_db
    reopened = await Db.open(db_path)
    try:
        restarted = ArtifactWriter(reopened, JobStore(reopened), (tmp_path,))
        result = await restarted.write(claim, profile, "file", "S02/B.strm", b"url")
    finally:
        await reopened.close()
    assert result["artifact_id"] == old["artifact_id"]
    assert not (tmp_path / "S01/A.strm").exists()
    assert (tmp_path / "S02/B.strm").read_bytes() == b"url"
    assert (await store.list_artifacts())["total"] == 1


async def test_unknown_owned_temp_collision_is_preserved_and_receipt_is_closed(strm_db, tmp_path, monkeypatch):
    store, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    stage = writer._stage
    occupied = None

    async def obstruct(claim, root, pending, content):
        nonlocal occupied
        occupied = root / pending["intent"]["temp"]
        occupied.write_bytes(b"unknown")
        await stage(claim, root, pending, content)

    monkeypatch.setattr(writer, "_stage", obstruct)
    with pytest.raises(MediaWorkflowError) as error:
        await writer.write(claim, profile, "file", "Film.strm", b"url")
    assert error.value.code == "PATH_CONFLICT" and occupied.read_bytes() == b"unknown"
    assert not (tmp_path / "Film.strm").exists()
    assert (await store.list_artifacts())["items"][0]["state"] == "missing"
    assert not await writer.jobs.has_unresolved(claim)


async def test_explicit_adoption_requires_exact_legacy_digest(strm_db, tmp_path):
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    original = tmp_path / "Film.strm"
    original.write_bytes(b"legacy-url")
    with pytest.raises(MediaWorkflowError) as error:
        await writer.write(claim, profile, "file", original.name, b"native", adopt_digest=sha256(b"other").hexdigest())
    assert error.value.code == "PATH_CONFLICT"
    assert original.read_bytes() == b"legacy-url"
    result = await writer.write(claim, profile, "file", original.name, b"native", adopt_digest=sha256(b"legacy-url").hexdigest())
    assert result["changed"] and original.read_bytes() == b"native"
    receipt = await writer.db.fetchone("SELECT kind,state FROM mw_operation_receipts")
    assert tuple(receipt) == ("adopt_strm", "confirmed")


async def test_in_place_replacements_retain_target_owner_group_and_access(strm_db, tmp_path):
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    original = tmp_path / "Film.strm"
    original.write_bytes(b"legacy")
    original.chmod(0o640)
    other_group = next((group for group in os.getgroups() if group != original.stat().st_gid), None)
    if other_group is not None:
        os.chown(original, -1, other_group)
    previous = original.stat()
    for value, digest in [(b"native", sha256(b"legacy").hexdigest()), (b"repaired", None), (b"legacy", None)]:
        result = await writer.write(claim, profile, "file", original.name, value, adopt_digest=digest)
        current = original.stat()
        assert result["changed"] and original.read_bytes() == value
        assert (stat.S_IMODE(current.st_mode), current.st_uid, current.st_gid) == (0o640, previous.st_uid, previous.st_gid)
    await writer.write(claim, profile, "second", "New.strm", b"first")
    assert stat.S_IMODE((tmp_path / "New.strm").stat().st_mode) == 0o600


async def test_unpreservable_access_stops_before_replacing_target(strm_db, tmp_path, monkeypatch):
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    original = tmp_path / "Film.strm"
    original.write_bytes(b"legacy")
    original.chmod(0o640)
    before = original.stat()

    def deny_access_change(fd, mode):
        raise PermissionError("read-only access metadata")

    monkeypatch.setattr(os, "fchmod", deny_access_change)
    with pytest.raises(MediaWorkflowError) as error:
        await writer.write(claim, profile, "file", original.name, b"native", adopt_digest=sha256(b"legacy").hexdigest())
    assert error.value.code == "PATH_CONFLICT"
    assert original.read_bytes() == b"legacy" and original.stat().st_ino == before.st_ino
    assert not await writer.jobs.has_unresolved(claim)
    assert not list(tmp_path.glob(".strm-*"))


async def test_replacement_stage_is_private_and_survives_restart(strm_db, tmp_path, monkeypatch):
    from hashlib import sha256

    from services.media_workflows.strm.writer import ArtifactWriter

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    original = tmp_path / "Film.strm"
    original.write_bytes(b"legacy")
    original.chmod(0o644)

    async def stop_before_install(*args):
        raise RuntimeError("interrupted before install")

    monkeypatch.setattr(writer, "_install", stop_before_install)
    digest = sha256(b"legacy").hexdigest()
    with pytest.raises(RuntimeError, match="interrupted before install"):
        await writer.write(claim, profile, "file", original.name, b"native", adopt_digest=digest)
    staged = next(path for path in tmp_path.rglob(".strm-*.tmp") if path.is_file())
    assert staged.parent != tmp_path and stat.S_IMODE(staged.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(staged.stat().st_mode) == 0o600 and original.read_bytes() == b"legacy"
    original.chmod(0o640)
    reopened = await Db.open(strm_db[2])
    try:
        restarted = ArtifactWriter(reopened, JobStore(reopened), (tmp_path,))
        await restarted.write(claim, profile, "file", original.name, b"native", adopt_digest=digest)
    finally:
        await reopened.close()
    assert original.read_bytes() == b"native" and stat.S_IMODE(original.stat().st_mode) == 0o640
    assert not list(tmp_path.glob(".strm-*"))


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin extended access lists")
async def test_unrepresentable_darwin_acl_preserves_original(strm_db, tmp_path):
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    original = tmp_path / "Film.strm"
    original.write_bytes(b"legacy")
    subprocess.run(["/bin/chmod", "+a", "everyone allow readattr", original], check=True)
    with pytest.raises(MediaWorkflowError) as error:
        await writer.write(claim, profile, "file", original.name, b"native", adopt_digest=sha256(b"legacy").hexdigest())
    assert error.value.code == "PATH_CONFLICT" and original.read_bytes() == b"legacy"
    assert not list(tmp_path.glob(".strm-*"))


async def test_replaced_private_staging_directory_is_left_to_its_owner(strm_db, tmp_path, monkeypatch):
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    original = tmp_path / "Film.strm"
    original.write_bytes(b"legacy")
    install = writer._install
    replacement = None

    async def switch_directory(*args):
        nonlocal replacement
        replacement = next(path for path in tmp_path.glob(".strm-*") if path.is_dir())
        replacement.rename(tmp_path / "parked")
        replacement.mkdir(mode=0o700)
        (replacement / "user-file").write_bytes(b"keep")
        await install(*args)

    monkeypatch.setattr(writer, "_install", switch_directory)
    with pytest.raises(MediaWorkflowError) as error:
        await writer.write(claim, profile, "file", original.name, b"changed", adopt_digest=sha256(b"legacy").hexdigest())
    assert error.value.code == "PATH_CONFLICT" and original.read_bytes() == b"legacy"
    assert (replacement / "user-file").read_bytes() == b"keep"
    assert not await writer.jobs.has_unresolved(claim)


async def test_historical_sibling_stage_is_recovered_with_current_permissions(strm_db, tmp_path, monkeypatch):
    import json
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    target = tmp_path / "Film.strm"
    target.write_bytes(b"legacy")
    digest = sha256(b"legacy").hexdigest()
    install = writer._install

    async def stop(*args):
        raise RuntimeError("old release stopped before install")

    monkeypatch.setattr(writer, "_install", stop)
    with pytest.raises(RuntimeError):
        await writer.write(claim, profile, "file", target.name, b"native", adopt_digest=digest)
    row = await writer.db.fetchone("SELECT operation_key,receipt_json FROM mw_operation_receipts")
    phase = json.loads(row["receipt_json"])
    staged = next(path for path in tmp_path.rglob(".strm-*.tmp") if path.is_file())
    area = staged.parent
    staged.rename(tmp_path / staged.name)
    area.rmdir()
    await writer.db.execute(
        "UPDATE mw_operation_receipts SET receipt_json=? WHERE operation_key=?", (json.dumps({"identity": phase["identity"]}), row["operation_key"])
    )
    target.chmod(0o644)
    monkeypatch.setattr(writer, "_install", install)
    await writer.write(claim, profile, "file", target.name, b"native", adopt_digest=digest)
    assert target.read_bytes() == b"native" and stat.S_IMODE(target.stat().st_mode) == 0o644
    assert not list(tmp_path.glob(".strm-*"))


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux POSIX access and default ACLs")
@pytest.mark.parametrize("named_reader", [None, 34567])
async def test_posix_acl_keeps_only_the_existing_readers(strm_db, tmp_path, named_reader):
    import struct
    from hashlib import sha256

    def acl(reader):
        # Linux posix_acl_xattr ABI, including one named user and its effective mask.
        no_id = 2**32 - 1
        entries = ((1, 6, no_id), (2, 4, reader), (4, 4, no_id), (16, 4, no_id), (32, 0, no_id))
        return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in entries)

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    original = tmp_path / "Film.strm"
    original.write_bytes(b"legacy")
    original.chmod(0o640)
    os.setxattr(tmp_path, "system.posix_acl_default", acl(34568))
    if named_reader is not None:
        os.setxattr(original, "system.posix_acl_access", acl(named_reader))
    await writer.write(claim, profile, "file", original.name, b"native", adopt_digest=sha256(b"legacy").hexdigest())
    assert original.read_bytes() == b"native" and stat.S_IMODE(original.stat().st_mode) == 0o640
    if named_reader is None:
        assert "system.posix_acl_access" not in os.listxattr(original)
    else:
        assert os.getxattr(original, "system.posix_acl_access") == acl(named_reader)


async def test_adoption_rejects_same_bytes_on_a_replaced_preview_inode(strm_db, tmp_path):
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    target = tmp_path / "Film.strm"
    target.write_bytes(b"legacy")
    preview = writer.inspect(tmp_path, target.name)
    target.rename(tmp_path / "parked")
    target.write_bytes(b"legacy")
    assert writer.inspect(tmp_path, target.name).identity != preview.identity
    with pytest.raises(MediaWorkflowError) as error:
        await writer.write(claim, profile, "file", target.name, b"native", adopt_digest=sha256(b"legacy").hexdigest(), adopt_identity=preview.identity)
    assert error.value.code == "PATH_CONFLICT" and target.read_bytes() == b"legacy"
    assert (await writer.db.fetchone("SELECT count(*) FROM mw_operation_receipts"))[0] == 0


async def test_resumed_adoption_checks_reserved_inode_and_can_replay_confirmed_result(strm_db, tmp_path, monkeypatch):
    from hashlib import sha256

    _, writer, claim, profile = await setup_writer(strm_db, tmp_path)
    target = tmp_path / "Film.strm"
    target.write_bytes(b"legacy")
    other = tmp_path / "Other.strm"
    other.write_bytes(b"legacy")
    preview = writer.inspect(tmp_path, target.name)
    digest = sha256(b"legacy").hexdigest()
    install = writer._install

    async def stop(*args):
        raise RuntimeError("stopped after reservation")

    async def adopt(identity):
        return await writer.write(claim, profile, "file", target.name, b"native", operation_key="adopt-one", adopt_digest=digest, adopt_identity=identity)

    monkeypatch.setattr(writer, "_install", stop)
    with pytest.raises(RuntimeError):
        await adopt(preview.identity)
    monkeypatch.setattr(writer, "_install", install)
    with pytest.raises(MediaWorkflowError) as error:
        await adopt(writer.inspect(tmp_path, other.name).identity)
    assert error.value.code == "PATH_CONFLICT" and target.read_bytes() == b"legacy"
    completed = await adopt(preview.identity)
    assert target.read_bytes() == b"native" and writer.inspect(tmp_path, target.name).identity != preview.identity
    assert await adopt(preview.identity) == completed
    monkeypatch.setattr(writer, "_install", stop)
    with pytest.raises(RuntimeError):
        await writer.write(claim, profile, "file", target.name, b"later", operation_key="later-operation")
    assert await adopt(preview.identity) == completed and target.read_bytes() == b"native"
