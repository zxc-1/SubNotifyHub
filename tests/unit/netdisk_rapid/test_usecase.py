import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.facade import NetdiskRapidFacade
from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import (
    DetectedShare,
    HashBundle,
    MaterialMode,
    NativeProbeResult,
    OpenListInput,
    ProviderMetadataBundle,
    RapidMaterial,
    RapidUploadResult,
    SameProviderReceiveCandidate,
    SameProviderReceiveResult,
    ShareInput,
    SourceCapability,
    SourceObject,
    SourceStage,
    TaskStatus,
    TransferMode,
)
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResult
from services.netdisk_rapid.options import EffectiveRapidOptions
from services.netdisk_rapid.range_reader import PreflightResult
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore
from services.netdisk_rapid.upload_fallback import UploadFallbackPolicy
from services.netdisk_rapid.usecase import NetdiskRapidUsecase

pytestmark = pytest.mark.asyncio


class FakeReader:
    last_status_code = None
    last_headers: dict[str, str] = {}

    async def read_range(self, offset: int, length: int) -> bytes:
        return b"abcdef"[offset : offset + length]


class FakeDetector:
    def detect(self, share):
        if "quark" in share.raw_url:
            return DetectedShare("quark_share", "qid", share.password, share.raw_url, "high")
        return DetectedShare("115_share", "swn123", share.password, share.raw_url, "high")


class FakeNativeRegistry:
    def __init__(self, result):
        self.result = result

    def probe(self, detected):
        return self.result


class FakeReceiver:
    def __init__(self, result):
        self.result = result
        self.called = False

    def receive(self, candidate, target_cid):
        self.called = True
        return self.result


class FakeFallback:
    def __init__(self, source, reader, refreshed_reader=None, refreshed_source=None):
        self.source = source
        self.reader = reader
        self.refreshed_reader = refreshed_reader
        self.refreshed_source = refreshed_source
        self.called = False
        self.refresh_called = False

    def resolve_source(self, source):
        self.called = True
        return type("FallbackResult", (), {"source": source, "range_reader": self.reader})()

    def resolve_dynamic_share(self, detected):
        self.called = True
        return type("FallbackResult", (), {"source": self.source, "range_reader": self.reader})()

    def refresh_source_link(self, source):
        self.refresh_called = True
        return type(
            "FallbackResult",
            (),
            {"source": self.refreshed_source or source, "range_reader": self.refreshed_reader or self.reader},
        )()


class FakeOpenListAdapter:
    def __init__(self, sources):
        self.sources = sources

    def object_for_input(self, source_input):
        return self.sources[0]

    def list_directory(self, path):
        return self.sources


class FakeResolver:
    def resolve_from_source(self, source, reader, stage):
        if source.is_dir:
            return RapidMaterial(MaterialMode.REJECT, SourceStage.NONE, source.name, source.size, None, None, False, "SOURCE_IS_DIRECTORY")
        return RapidMaterial(MaterialMode.STRICT_RAPID, stage, source.name, source.size, source.hashes.sha1, "c" * 40, True, "test")


class FakeTarget:
    def __init__(self, success=True, error_code="TARGET_RAPID_MISS"):
        self.success = success
        self.error_code = error_code
        self.requests = []

    def rapid_upload(self, request, range_reader):
        self.requests.append((request, range_reader))
        if self.success:
            return RapidUploadResult(True, "file-id", 2, True)
        return RapidUploadResult(False, None, 7, False, self.error_code)


class FakeUploader:
    def __init__(self):
        self.called = False

    def upload(self, source, reader, target_cid):
        self.called = True
        return RapidUploadResult(True, "uploaded-id", 1, False)


class FailedUploader:
    def upload(self, source, reader, target_cid):
        return RapidUploadResult(
            False,
            None,
            200,
            False,
            "UPLOAD_FALLBACK_FAILED",
            "target upload response was not valid JSON (HTTP 200)",
        )


class ProgressUploader:
    def __init__(self):
        self.called = False

    async def upload(
        self,
        source_identity,
        reader,
        target_cid,
        *,
        file_name=None,
        file_size=None,
        file_sha1=None,
        target_type=None,
        progress_sink=None,
    ):
        self.called = True
        assert file_sha1 == "B" * 40
        assert progress_sink is not None
        await progress_sink(3, 6)
        await progress_sink(6, 6)
        return RapidUploadResult(True, "uploaded-id", 1, False)


class FakePreflight:
    def __init__(self, results):
        self.results = list(results)

    def check(self, reader):
        if not self.results:
            return PreflightResult(True, True, None)
        return self.results.pop(0)


class RaisingDynamicFallback(FakeFallback):
    def __init__(self, code="OPENLIST_CAPABILITY_CHECK_FAILED", message="capability check failed"):
        super().__init__(source(), None)
        self.code = code
        self.message = message

    def resolve_dynamic_share(self, detected):
        self.called = True
        raise NetdiskRapidError(self.code, self.message)


def source(name="a.mkv", sha1="B" * 40):
    return SourceObject(
        "openlist",
        f"source:{name}",
        f"/{name}",
        name,
        6,
        False,
        HashBundle(sha1=sha1, provenance="openlist"),
        SourceCapability(can_read_range=True),
        "url",
        {},
    )


def receive_candidate():
    return SameProviderReceiveCandidate("115_share", "swn123", "abcd", "snap", "0", "fid", "a.mkv", 6)


def usecase(native, fallback, targets, *, receiver=None, uploader=None, policy=None, store=None):
    return NetdiskRapidUsecase(
        FakeDetector(),
        native,
        receiver or FakeReceiver(SameProviderReceiveResult(False, None)),
        fallback,
        FakeOpenListAdapter([source()]),
        FakeResolver(),
        targets,
        uploader=uploader,
        upload_policy=policy,
        store=store,
    )


async def test_share_usecase_records_receive_failure_then_falls_back():
    native = FakeNativeRegistry(NativeProbeResult(receive_candidate=receive_candidate(), error_code="NATIVE_PROBE_INSUFFICIENT"))
    receiver = FakeReceiver(SameProviderReceiveResult(False, None, "SAME_PROVIDER_RECEIVE_FAILED", "busy"))
    fallback = FakeFallback(source(), FakeReader())
    target = FakeTarget()
    app = usecase(native, fallback, {"115_normal": target, "115_open": FakeTarget()}, receiver=receiver)

    result = await app.transfer_share(ShareInput("https://115.com/s/swn123", "abcd"), target_cid="0", target_type="115_normal")

    assert result.success is True
    assert result.transfer_mode is TransferMode.TARGET_HASH_RAPID
    assert result.attempts[0].error_code == "NATIVE_PROBE_INSUFFICIENT"
    assert result.attempts[1].error_code == "SAME_PROVIDER_RECEIVE_FAILED"
    assert app.store.get_probe_failure("115_share", "swn123") == "NATIVE_PROBE_INSUFFICIENT"
    assert app.store.list_tasks()[-1].source_type == "dynamic_share"
    assert fallback.called is True


async def test_same_provider_receive_success_records_share_task():
    native = FakeNativeRegistry(NativeProbeResult(receive_candidate=receive_candidate()))
    receiver = FakeReceiver(SameProviderReceiveResult(True, "target-fid"))
    app = usecase(native, FakeFallback(None, None), {"115_normal": FakeTarget(), "115_open": FakeTarget()}, receiver=receiver)

    result = await app.transfer_share(ShareInput("https://115.com/s/swn123", "abcd"), target_cid="0", target_type="115_normal")

    assert result.success is True
    task = app.store.list_tasks()[-1]
    assert task.source_type == "share_url"
    assert task.transfer_mode is TransferMode.SAME_PROVIDER_RECEIVE
    assert task.status.value == "success"


async def test_native_strict_uses_normalized_source_identity():
    native_source = source("native.mkv", "A" * 40)
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "native.mkv", 6, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=native_source, range_reader=FakeReader()))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": FakeTarget(), "115_open": target})

    result = await app.transfer_share(ShareInput("https://115.com/s/swn123", "abcd"), target_cid="0", target_type="115_open")

    assert result.success is True
    assert target.requests[0][0].source_identity == native_source.identity
    assert app.store.list_tasks()[-1].source_type == "share_url"
    assert app.store.list_tasks()[-1].transfer_mode is TransferMode.TARGET_HASH_RAPID
    assert app.store.get_material(native_source.identity, 6, "native")["full_sha1"] == "A" * 40


async def test_native_strict_without_source_object_builds_stable_identity():
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "native.mkv", 6, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=None, range_reader=FakeReader()))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": target, "115_open": FakeTarget()})

    result = await app.transfer_share(ShareInput("https://115.com/s/swn123", "abcd"), target_cid="0", target_type="115_normal")

    assert result.success is True
    assert target.requests[0][0].source_identity == f"native:115_share:swn123:{'A' * 40}:6"


async def test_native_strict_rejects_when_reader_cannot_preflight():
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "native.mkv", 6, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=None, range_reader=None))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": target, "115_open": FakeTarget()})

    result = await app.transfer_share(ShareInput("https://115.com/s/swn123", "abcd"), target_cid="0", target_type="115_normal")

    assert result.success is False
    assert result.error_code == "SOURCE_RANGE_UNAVAILABLE"
    assert target.requests == []


async def test_openlist_path_and_share_inputs_select_target_by_type_and_record_tasks():
    normal_target = FakeTarget()
    open_target = FakeTarget()
    store = InMemoryNetdiskRapidStore()
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": normal_target, "115_open": open_target},
        store=store,
    )

    path_result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")
    share_result = await app.transfer_openlist(OpenListInput("share", None, "sid", "pw", None), target_cid="0", target_type="115_open")

    assert path_result.success is True
    assert share_result.success is True
    assert len(normal_target.requests) == 1
    assert len(open_target.requests) == 1
    tasks = store.list_tasks()
    assert len(tasks) == 2
    assert tasks[0].source_type == "openlist_path"
    assert tasks[1].source_type == "openlist_share"
    assert store.get_material("source:a.mkv", 6, "test")["preid"] == "c" * 40


async def test_preflight_refreshes_link_before_resolving_material():
    normal_target = FakeTarget()
    store = InMemoryNetdiskRapidStore()
    stale_source = source()
    refreshed_source = SourceObject(
        "openlist",
        stale_source.identity,
        stale_source.path,
        stale_source.name,
        stale_source.size,
        False,
        stale_source.hashes,
        stale_source.capability,
        "https://example.invalid/refreshed",
        {"User-Agent": "test"},
    )
    fallback = FakeFallback(stale_source, None, FakeReader(), refreshed_source)
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        fallback,
        {"115_normal": normal_target, "115_open": FakeTarget()},
        store=store,
    )

    result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is True
    assert fallback.refresh_called is True
    cached_link = store.get_link(stale_source.identity)
    assert cached_link["url"] == "[REDACTED_URL]"
    assert cached_link["url_hash"]
    assert len(normal_target.requests) == 1


async def test_rapid_then_upload_runs_only_for_miss_with_policy_size_allowed():
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    uploader = FakeUploader()
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
        uploader=uploader,
        policy=UploadFallbackPolicy(enabled=True, max_bytes=6),
    )

    result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is True
    assert result.transfer_mode is TransferMode.RAPID_THEN_UPLOAD
    assert uploader.called is True
    assert app.store.list_tasks()[-1].transfer_mode is TransferMode.RAPID_THEN_UPLOAD
    assert any(a.phase == "upload_fallback" for a in result.attempts)


async def test_rapid_then_upload_propagates_upload_failure_instead_of_rapid_miss():
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
        uploader=FailedUploader(),
        policy=UploadFallbackPolicy(enabled=True, max_bytes=6),
    )

    result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert result.error_message == "target upload response was not valid JSON (HTTP 200)"
    assert app.store.list_tasks()[-1].error_code == "UPLOAD_FALLBACK_FAILED"
    assert app.store.list_tasks()[-1].error_message == "target upload response was not valid JSON (HTTP 200)"


async def test_openlist_usecase_reports_preflight_hash_rapid_and_upload_progress():
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    uploader = ProgressUploader()
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
        uploader=uploader,
        policy=UploadFallbackPolicy(enabled=True, max_bytes=6),
    )
    updates: list[tuple[TaskStatus, int, int]] = []

    async def progress_sink(status: TaskStatus, done: int, total: int) -> None:
        updates.append((status, done, total))

    result = await app.transfer_openlist(
        OpenListInput("path", "/a.mkv", None, None, None),
        target_cid="0",
        target_type="115_normal",
        progress_sink=progress_sink,
    )

    assert result.success is True
    assert uploader.called is True
    assert updates == [
        (TaskStatus.PREFLIGHTING, 0, 6),
        (TaskStatus.HASHING, 0, 6),
        (TaskStatus.RAPIDING, 0, 6),
        (TaskStatus.UPLOADING, 0, 6),
        (TaskStatus.UPLOADING, 3, 6),
        (TaskStatus.UPLOADING, 6, 6),
    ]


async def test_successful_openlist_rapid_records_preflight_metadata_and_target_phases():
    target = FakeTarget(success=True)
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
    )

    result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    phases = [attempt.phase for attempt in result.attempts]
    assert result.success is True
    assert "source_metadata_bridge" in phases
    assert "preflight_range" in phases
    assert "target_rapid_init" in phases
    assert "target_sign_check" in phases


async def test_rapid_miss_records_attempt_with_stable_target_rapid_init_phase():
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
    )

    result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is False
    miss_attempts = [a for a in result.attempts if a.transfer_mode is TransferMode.TARGET_HASH_RAPID]
    assert len(miss_attempts) == 1
    assert miss_attempts[0].phase == "target_rapid_init"


async def test_rapid_miss_records_direct_link_only_attempt_when_source_can_get_download_link():
    direct_source = SourceObject(
        "openlist",
        "source:direct.mkv",
        "/direct.mkv",
        "direct.mkv",
        6,
        False,
        HashBundle(sha1="B" * 40, provenance="openlist"),
        SourceCapability(can_read_range=True, can_get_download_link=True),
        "url",
        {},
    )
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    app = NetdiskRapidUsecase(
        FakeDetector(),
        FakeNativeRegistry(NativeProbeResult()),
        FakeReceiver(SameProviderReceiveResult(False, None)),
        FakeFallback(direct_source, FakeReader()),
        FakeOpenListAdapter([direct_source]),
        FakeResolver(),
        {"115_normal": target, "115_open": FakeTarget()},
    )

    result = await app.transfer_openlist(OpenListInput("path", "/direct.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is False
    direct_attempts = [a for a in result.attempts if a.transfer_mode is TransferMode.DIRECT_LINK_ONLY]
    assert len(direct_attempts) == 1
    assert direct_attempts[0].phase == "direct_link_only"
    assert direct_attempts[0].error_code == "DIRECT_LINK_AVAILABLE_NOT_TRANSFERRED"


async def test_rapid_miss_executes_planned_same_provider_receive_for_openlist_source():
    same_provider_source = SourceObject(
        "115_share",
        "source:115-share-a",
        "/115/a.mkv",
        "a.mkv",
        6,
        False,
        HashBundle(sha1="B" * 40, provenance="openlist"),
        SourceCapability(can_read_range=True, can_direct_receive=True),
        "url",
        {},
        ProviderMetadataBundle(
            file_id="fid",
            pickcode="pick",
            raw={"share_code": "swn123", "receive_code": "abcd", "snap_id": "snap", "cid": "0"},
        ),
    )
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    receiver = FakeReceiver(SameProviderReceiveResult(True, "target-fid"))
    app = NetdiskRapidUsecase(
        FakeDetector(),
        FakeNativeRegistry(NativeProbeResult()),
        receiver,
        FakeFallback(same_provider_source, FakeReader()),
        FakeOpenListAdapter([same_provider_source]),
        FakeResolver(),
        {"115_normal": target, "115_open": FakeTarget()},
    )

    result = await app.transfer_openlist(OpenListInput("path", "/115/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is True
    assert result.transfer_mode is TransferMode.SAME_PROVIDER_RECEIVE
    assert receiver.called is True
    assert app.store.list_tasks()[-1].transfer_mode is TransferMode.SAME_PROVIDER_RECEIVE
    receive_attempts = [a for a in result.attempts if a.transfer_mode is TransferMode.SAME_PROVIDER_RECEIVE]
    assert receive_attempts[-1].phase == "same_provider_receive"


async def test_transfer_openlist_honors_per_task_hybrid_option_when_global_resolver_disallows_it():
    no_sha1_source = source("nohash.mkv", None)
    target = FakeTarget()
    app = NetdiskRapidUsecase(
        FakeDetector(),
        FakeNativeRegistry(NativeProbeResult()),
        FakeReceiver(SameProviderReceiveResult(False, None)),
        FakeFallback(no_sha1_source, FakeReader()),
        FakeOpenListAdapter([no_sha1_source]),
        RapidMaterialResolver(allow_hybrid_hash=False, hybrid_max_bytes=0),
        {"115_normal": target, "115_open": FakeTarget()},
    )

    result = await app.transfer_openlist(
        OpenListInput("path", "/nohash.mkv", None, None, None),
        target_cid="0",
        target_type="115_normal",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=6,
            allow_upload_fallback=False,
            upload_fallback_max_bytes=0,
        ),
    )

    assert result.success is True
    assert app.store.list_tasks()[-1].material_mode is MaterialMode.HYBRID_HASH_THEN_RAPID


async def test_transfer_openlist_honors_per_task_upload_fallback_option_when_global_policy_disallows_it():
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    uploader = FakeUploader()
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
        uploader=uploader,
        policy=UploadFallbackPolicy(enabled=False, max_bytes=0),
    )

    result = await app.transfer_openlist(
        OpenListInput("path", "/a.mkv", None, None, None),
        target_cid="0",
        target_type="115_normal",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=False,
            hybrid_max_bytes=0,
            allow_upload_fallback=True,
            upload_fallback_max_bytes=6,
        ),
    )

    assert result.success is True
    assert result.transfer_mode is TransferMode.RAPID_THEN_UPLOAD
    assert uploader.called is True


async def test_transfer_openlist_treats_string_false_upload_fallback_option_as_disabled():
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    uploader = FakeUploader()
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
        uploader=uploader,
        policy=UploadFallbackPolicy(enabled=False, max_bytes=0),
    )

    result = await app.transfer_openlist(
        OpenListInput("path", "/a.mkv", None, None, None),
        target_cid="0",
        target_type="115_normal",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=False,
            hybrid_max_bytes=0,
            allow_upload_fallback="false",
            upload_fallback_max_bytes=6,
        ),
    )

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISS"
    assert uploader.called is False


async def test_rapid_then_upload_does_not_run_for_auth_failure_or_oversize():
    uploader = FakeUploader()
    auth_fail = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": FakeTarget(success=False, error_code="TARGET_AUTH_FAILED"), "115_open": FakeTarget()},
        uploader=uploader,
        policy=UploadFallbackPolicy(enabled=True, max_bytes=6),
    )

    auth_result = await auth_fail.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert auth_result.success is False
    assert uploader.called is False

    oversize_uploader = FakeUploader()
    oversize = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": FakeTarget(success=False, error_code="TARGET_RAPID_MISS"), "115_open": FakeTarget()},
        uploader=oversize_uploader,
        policy=UploadFallbackPolicy(enabled=True, max_bytes=5),
    )

    oversize_result = await oversize.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert oversize_result.success is False
    assert oversize_uploader.called is False


class TypeErrorUploader:
    def __init__(self):
        self.calls = 0

    def upload(
        self,
        source_identity,
        reader,
        target_cid,
        *,
        file_name=None,
        file_size=None,
        target_type=None,
    ):
        self.calls += 1
        raise TypeError("internal upload bug")


async def test_upload_fallback_internal_typeerror_is_not_retried_as_legacy_signature():
    target = FakeTarget(success=False, error_code="TARGET_RAPID_MISS")
    uploader = TypeErrorUploader()
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), FakeReader()),
        {"115_normal": target, "115_open": FakeTarget()},
        uploader=uploader,
        policy=UploadFallbackPolicy(enabled=True, max_bytes=6),
    )

    with pytest.raises(TypeError, match="internal upload bug"):
        await app.transfer_openlist(
            OpenListInput("path", "/a.mkv", None, None, None),
            target_cid="0",
            target_type="115_normal",
        )

    assert uploader.calls == 1


async def test_openlist_preflight_preserves_refresh_failure_code():
    target = FakeTarget()
    app = usecase(
        FakeNativeRegistry(NativeProbeResult()),
        FakeFallback(source(), None),
        {"115_normal": target, "115_open": FakeTarget()},
    )
    app.preflight = FakePreflight(
        [
            PreflightResult(False, False, 200, "SOURCE_PREFLIGHT_FAILED"),
            PreflightResult(False, False, 200, "SOURCE_PREFLIGHT_FAILED"),
        ]
    )

    result = await app.transfer_openlist(OpenListInput("path", "/a.mkv", None, None, None), target_cid="0", target_type="115_normal")

    assert result.success is False
    assert result.error_code == "SOURCE_PREFLIGHT_FAILED"
    assert result.error_message == "source preflight failed"
    task = app.store.list_tasks()[-1]
    assert task.error_code == "SOURCE_PREFLIGHT_FAILED"
    assert task.error_message == "source preflight failed"
    assert target.requests == []


async def test_native_preflight_preserves_failure_code_without_source_object():
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "native.mkv", 6, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=None, range_reader=FakeReader()))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": target, "115_open": FakeTarget()})
    app.preflight = FakePreflight([PreflightResult(False, False, 200, "SOURCE_PREFLIGHT_FAILED")])

    result = await app.transfer_share(ShareInput("https://115.com/s/swn123", "abcd"), target_cid="0", target_type="115_normal")

    assert result.success is False
    assert result.error_code == "SOURCE_PREFLIGHT_FAILED"
    assert result.error_message == "native source preflight failed"
    task = app.store.list_tasks()[-1]
    assert task.error_code == "SOURCE_PREFLIGHT_FAILED"
    assert task.error_message == "native source preflight failed"
    assert target.requests == []


async def test_dynamic_fallback_error_records_reject_attempt():
    native = FakeNativeRegistry(NativeProbeResult(error_code="NATIVE_PROBE_UNIMPLEMENTED", error_message="not implemented"))
    fallback = RaisingDynamicFallback("OPENLIST_CAPABILITY_CHECK_FAILED", "capability check failed")
    app = usecase(native, fallback, {"115_normal": FakeTarget(), "115_open": FakeTarget()})

    result = await app.transfer_share(ShareInput("https://pan.quark.cn/s/qid"), target_cid="0", target_type="115_normal")

    assert result.success is False
    assert result.error_code == "OPENLIST_CAPABILITY_CHECK_FAILED"
    assert [attempt.error_code for attempt in result.attempts] == [
        "NATIVE_PROBE_UNIMPLEMENTED",
        "OPENLIST_CAPABILITY_CHECK_FAILED",
    ]
    assert result.attempts[-1].transfer_mode is TransferMode.REJECT
    assert result.attempts[-1].material_mode is MaterialMode.REJECT
    assert result.attempts[-1].source_stage is SourceStage.NONE
    assert app.store.list_tasks()[-1].error_code == "OPENLIST_CAPABILITY_CHECK_FAILED"


class ReleasingDynamicFallback(FakeFallback):
    def __init__(self, src, reader):
        super().__init__(src, reader)
        self.released = 0

    def resolve_dynamic_share(self, detected):
        self.called = True

        async def _release():
            self.released += 1

        return OpenListFallbackResult(source=self.source, range_reader=self.reader, release=_release)


async def test_dynamic_share_releases_lease_after_success():
    native = FakeNativeRegistry(NativeProbeResult(error_code="NATIVE_PROBE_INSUFFICIENT"))
    fallback = ReleasingDynamicFallback(source(), FakeReader())
    target = FakeTarget()
    app = usecase(native, fallback, {"115_normal": target, "115_open": FakeTarget()})

    result = await app.transfer_share(ShareInput("https://pan.quark.cn/s/qid"), target_cid="0", target_type="115_normal")

    assert result.success is True
    assert fallback.released == 1


async def test_dynamic_share_releases_lease_after_failure():
    native = FakeNativeRegistry(NativeProbeResult(error_code="NATIVE_PROBE_INSUFFICIENT"))
    fallback = ReleasingDynamicFallback(source(), FakeReader())
    target = FakeTarget(success=False)
    app = usecase(native, fallback, {"115_normal": target, "115_open": FakeTarget()})

    result = await app.transfer_share(ShareInput("https://pan.quark.cn/s/qid"), target_cid="0", target_type="115_normal")

    assert result.success is False
    assert fallback.released == 1


async def test_facade_get_openlist_capabilities_delegates_refresh() -> None:
    class FakeCapabilityGateway:
        def __init__(self) -> None:
            self.refreshes: list[bool] = []
            self.result = object()

        async def get_capabilities(self, refresh: bool = False):
            self.refreshes.append(refresh)
            return self.result

    gateway = FakeCapabilityGateway()
    facade = NetdiskRapidFacade(object(), capability_gateway=gateway)

    result = await facade.get_openlist_capabilities(refresh=True)

    assert result is gateway.result
    assert gateway.refreshes == [True]


async def test_facade_probe_share_delegates_to_share_lister() -> None:
    from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing

    class FakeLister:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str | None, str]] = []

        async def list_share(self, raw_url: str, password: str | None, *, cid: str = "0") -> RapidShareListing:
            self.calls.append((raw_url, password, cid))
            return RapidShareListing(entries=(RapidShareEntry(name="a.mkv", size=1, is_dir=False, ref="a"),), total=1)

    lister = FakeLister()
    facade = NetdiskRapidFacade(object(), capability_gateway=object(), share_lister=lister)

    listing = await facade.probe_share(raw_url="https://pan.quark.cn/s/qid", password="pw", cid="/mount/x")

    assert [entry.name for entry in listing.entries] == ["a.mkv"]
    assert lister.calls == [("https://pan.quark.cn/s/qid", "pw", "/mount/x")]


async def test_facade_probe_share_without_lister_raises_runtime_unavailable() -> None:
    facade = NetdiskRapidFacade(object(), capability_gateway=object())

    with pytest.raises(NetdiskRapidError) as exc:
        await facade.probe_share(raw_url="https://pan.quark.cn/s/qid", password=None)

    assert exc.value.code == "NETDISK_RAPID_RUNTIME_UNAVAILABLE"


async def test_single_confirm_gate_pauses_oversize_file_without_reject():
    native_source = source("big.mkv", "A" * 40)
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "big.mkv", 5_000_000_000, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=native_source, range_reader=FakeReader()))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": FakeTarget(), "115_open": target})

    result = await app.transfer_share(
        ShareInput("https://115.com/s/swn123", "abcd"),
        target_cid="0",
        target_type="115_open",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=False,
            hybrid_max_bytes=0,
            allow_upload_fallback=False,
            upload_fallback_max_bytes=0,
            single_confirm_max_bytes=1_000_000_000,
        ),
    )

    assert result.pending_confirmation is True
    assert result.pending_reason == "oversize"
    assert result.pending_name == "big.mkv"
    assert result.pending_size == 5_000_000_000
    assert result.success is False
    # 闸门暂停：没有真正调用目标端秒传。
    assert target.requests == []


async def test_single_confirm_gate_allows_small_file_below_threshold():
    native_source = source("small.mkv", "A" * 40)
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "small.mkv", 100, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=native_source, range_reader=FakeReader()))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": FakeTarget(), "115_open": target})

    result = await app.transfer_share(
        ShareInput("https://115.com/s/swn123", "abcd"),
        target_cid="0",
        target_type="115_open",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=False,
            hybrid_max_bytes=0,
            allow_upload_fallback=False,
            upload_fallback_max_bytes=0,
            single_confirm_max_bytes=1_000_000_000,
        ),
    )

    assert result.success is True
    assert result.pending_confirmation is False


async def test_single_confirm_gate_skipped_when_confirmed():
    native_source = source("big.mkv", "A" * 40)
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "big.mkv", 5_000_000_000, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=native_source, range_reader=FakeReader()))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": FakeTarget(), "115_open": target})

    result = await app.transfer_share(
        ShareInput("https://115.com/s/swn123", "abcd"),
        target_cid="0",
        target_type="115_open",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=False,
            hybrid_max_bytes=0,
            allow_upload_fallback=False,
            upload_fallback_max_bytes=0,
            single_confirm_max_bytes=1_000_000_000,
            skip_confirm_gate=True,
        ),
    )

    assert result.success is True
    assert result.pending_confirmation is False
    assert len(target.requests) == 1


async def test_single_confirm_gate_disabled_when_threshold_zero():
    native_source = source("big.mkv", "A" * 40)
    material = RapidMaterial(MaterialMode.STRICT_RAPID, SourceStage.NATIVE, "big.mkv", 5_000_000_000, "A" * 40, "b" * 40, True, "native")
    native = FakeNativeRegistry(NativeProbeResult(material=material, source_object=native_source, range_reader=FakeReader()))
    target = FakeTarget()
    app = usecase(native, FakeFallback(None, None), {"115_normal": FakeTarget(), "115_open": target})

    result = await app.transfer_share(
        ShareInput("https://115.com/s/swn123", "abcd"),
        target_cid="0",
        target_type="115_open",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=False,
            hybrid_max_bytes=0,
            allow_upload_fallback=False,
            upload_fallback_max_bytes=0,
            single_confirm_max_bytes=0,
        ),
    )

    assert result.success is True
    assert result.pending_confirmation is False


def _hybrid_reject_app(uploader, *, store=None):
    """无 SHA1 源 + 极小 hybrid 上限 → material 阶段产出 SOURCE_HYBRID_SIZE_LIMIT（秒传物理做不到）。"""
    no_sha1 = source("big.mkv", None)
    return NetdiskRapidUsecase(
        FakeDetector(),
        FakeNativeRegistry(NativeProbeResult()),
        FakeReceiver(SameProviderReceiveResult(False, None)),
        FakeFallback(no_sha1, FakeReader()),
        FakeOpenListAdapter([no_sha1]),
        RapidMaterialResolver(allow_hybrid_hash=True, hybrid_max_bytes=1),
        {"115_normal": FakeTarget(), "115_open": FakeTarget()},
        uploader=uploader,
        store=store,
    )


async def test_hybrid_size_limit_pauses_for_upload_confirm_gate_b():
    # 大文件秒传算不了哈希（SOURCE_HYBRID_SIZE_LIMIT）：确认点 B 开启 → 挂起问「是否真实上传」，不直接失败。
    uploader = FakeUploader()
    app = _hybrid_reject_app(uploader)

    result = await app.transfer_openlist(
        OpenListInput("path", "/big.mkv", None, None, None),
        target_cid="0",
        target_type="115_normal",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=1,
            allow_upload_fallback=True,
            upload_fallback_max_bytes=1000,
            upload_fallback_confirm=True,
        ),
    )

    assert result.pending_confirmation is True
    assert result.pending_reason == "upload_fallback"
    assert result.pending_name == "big.mkv"
    assert result.success is False
    # 闸门暂停：没有真正上传。
    assert uploader.called is False


async def test_hybrid_size_limit_confirmed_runs_real_upload():
    # 确认点 B 已确认（upload_fallback_confirmed）→ 放行真实上传，成功记 RAPID_THEN_UPLOAD。
    uploader = FakeUploader()
    app = _hybrid_reject_app(uploader)

    result = await app.transfer_openlist(
        OpenListInput("path", "/big.mkv", None, None, None),
        target_cid="0",
        target_type="115_normal",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=1,
            allow_upload_fallback=True,
            upload_fallback_max_bytes=1000,
            upload_fallback_confirm=True,
            upload_fallback_confirmed=True,
        ),
    )

    assert result.success is True
    assert result.transfer_mode is TransferMode.RAPID_THEN_UPLOAD
    assert uploader.called is True


async def test_hybrid_size_limit_without_upload_fallback_still_fails():
    # 上传兜底未开：维持原行为直接失败（错误提示引导开启上传兜底），不静默耗流量。
    uploader = FakeUploader()
    app = _hybrid_reject_app(uploader)

    result = await app.transfer_openlist(
        OpenListInput("path", "/big.mkv", None, None, None),
        target_cid="0",
        target_type="115_normal",
        options=EffectiveRapidOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=1,
            allow_upload_fallback=False,
            upload_fallback_max_bytes=0,
        ),
    )

    assert result.success is False
    assert result.error_code == "SOURCE_HYBRID_SIZE_LIMIT"
    assert result.pending_confirmation is False
    assert uploader.called is False
