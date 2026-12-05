from dataclasses import asdict

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import MigrationReport


def test_error_keeps_message_code_and_retry_details():
    error = MediaWorkflowError("RATE_LIMITED", "retry later", retryable=True, details={"retry_at_ms": 30_000})

    assert str(error) == error.message == "retry later"
    assert error.code == "RATE_LIMITED"
    assert error.retryable is True
    assert error.details == {"retry_at_ms": 30_000}


def test_error_is_permanent_without_explicit_retryability():
    error = MediaWorkflowError("MEDIA_SCHEMA_MISMATCH", "schema changed")

    assert error.retryable is False
    assert error.details is None


@pytest.mark.parametrize("applied", [(1, 2, 3, 4), ()])
def test_migration_report_only_contains_current_version_and_versions_applied_this_time(applied):
    report = MigrationReport(applied=applied, current_version=4)

    assert asdict(report) == {"applied": applied, "current_version": 4}


def test_command_retains_library_owner_and_actor_context():
    from domain.media_workflows.models import CommandContext, JobClaim, JobCommand, JobReceipt

    context = CommandContext("admin:1", "admin_api", "req", "trace", "native:example", "upstream-trace", "span")
    command = JobCommand("library.scan", "root:0", "request:one", {"root_id": "0"}, 1, "library:default", context, parent_job_id="parent")
    receipt = JobReceipt("job", "queued", 1, 1, True)
    claim = JobClaim("job", 1, 3, "worker", 30_000)

    assert command.context.actor_key == "admin:1"
    assert command.owner_key == "library:default"
    assert command.context.parent_span_id == "span"
    assert command.priority == 50
    assert command.parent_job_id == "parent"
    assert receipt.job_id == claim.job_id
    assert claim.lease_epoch == 3


@pytest.mark.parametrize(
    ("initial", "target", "allowed"),
    [
        ("queued", "running", True),
        ("queued", "succeeded", False),
        ("running", "waiting_external", True),
        ("running", "queued", True),
        ("waiting_retry", "queued", True),
        ("waiting_external", "queued", True),
        ("waiting_external", "waiting_external", True),
        ("reconciling", "reconciling", True),
        ("cancel_requested", "cancel_requested", True),
        ("running", "running", False),
        ("waiting_external", "waiting_review", True),
        ("waiting_external", "running", False),
        ("waiting_review", "queued", True),
        ("reconciling", "succeeded", True),
        ("reconciling", "waiting_review", True),
        ("reconciling", "running", False),
        ("cancel_requested", "reconciling", True),
        ("cancel_requested", "cancelled", True),
        ("cancel_requested", "succeeded", False),
        ("failed", "queued", True),
        ("partial_success", "queued", True),
        ("cancelled", "queued", False),
        ("succeeded", "queued", False),
        ("unknown", "queued", False),
    ],
)
def test_job_transition_contract(initial, target, allowed):
    from domain.media_workflows.states import can_transition_job

    assert can_transition_job(initial, target) is allowed


def test_reconciliation_keeps_pending_cancellation():
    from domain.media_workflows.states import CONTROL_JOB_STATES, can_transition_job

    assert CONTROL_JOB_STATES == {"waiting_external", "reconciling", "cancel_requested"}
    assert can_transition_job("reconciling", "cancelled", cancellation_requested=True)
    assert not can_transition_job("reconciling", "succeeded", cancellation_requested=True)
    assert not can_transition_job("reconciling", "queued", cancellation_requested=True)


@pytest.mark.parametrize(
    ("media_type", "season", "episode", "valid"),
    [
        ("movie", -1, -1, True),
        ("movie", 0, 1, False),
        ("tv", 0, 1, True),
        ("tv", 1, 2, True),
        ("tv", -1, 1, False),
        ("tv", 0, 0, False),
        ("tv", True, 1, False),
        ("unknown", 0, 1, False),
    ],
)
def test_episode_identity_keeps_specials_and_movie_sentinels(media_type, season, episode, valid):
    from domain.media_workflows.models import EpisodeKey

    if valid:
        assert EpisodeKey(media_type, 17, season, episode) in {EpisodeKey(media_type, 17, season, episode)}
    else:
        with pytest.raises(ValueError):
            EpisodeKey(media_type, 17, season, episode)


def test_pre_match_evidence_keeps_multiepisode_specials_without_a_tmdb_identity():
    from domain.media_workflows.models import ParsedName

    parsed = ParsedName("Example", None, ((0, 1), (0, 2)), {"resolution": "1080p"}, None)

    assert parsed.season_episodes == ((0, 1), (0, 2))
    assert parsed.explicit_tmdb_id is None


def test_quality_minimum_rejects_unknown_and_low_resolution():
    from domain.media_workflows.models import MediaEvidence
    from domain.media_workflows.policies import QualityPolicy, evaluate_quality

    policy = QualityPolicy(revision=3, min_resolution="1080p")
    unknown = evaluate_quality(MediaEvidence("Example", None, (), {"size": 20_000_000_000}, 0.99, ()), policy)
    below = evaluate_quality(MediaEvidence("Example", None, (), {"resolution": "720p"}, 0.99, ()), policy)
    met = evaluate_quality(MediaEvidence("Example", None, (), {"resolution": "1080p"}, 0.6, ()), policy)

    assert not unknown.allowed and unknown.reason_codes == ("QUALITY_RESOLUTION_UNKNOWN",)
    assert not below.allowed and below.reason_codes == ("QUALITY_RESOLUTION_BELOW_MINIMUM",)
    assert met.allowed and met.policy_revision == 3


def test_quality_preferences_rank_without_overriding_hard_exclusions():
    from domain.media_workflows.models import MediaEvidence
    from domain.media_workflows.policies import QualityPolicy, evaluate_quality

    policy = QualityPolicy(revision=1, excluded_keywords=("Trailer",), preferred_hdr=("dolby vision", "hdr10"), preferred_video_codecs=("hevc",))
    preferred = evaluate_quality(MediaEvidence("Example", None, (), {"hdr": "Dolby Vision", "video_codec": "HEVC"}, 0.3, ()), policy)
    regular = evaluate_quality(MediaEvidence("Example", None, (), {"hdr": "HDR10", "video_codec": "h264"}, 0.9, ()), policy)
    trailer = evaluate_quality(MediaEvidence("Example.TRAILER", None, (), {"hdr": "Dolby Vision", "video_codec": "HEVC"}, 0.3, ()), policy)

    assert preferred.allowed and regular.allowed
    assert preferred.rank_components["hdr"] > regular.rank_components["hdr"]
    assert preferred.rank_components["video_codec"] > regular.rank_components["video_codec"]
    assert not trailer.allowed and trailer.reason_codes == ("QUALITY_EXCLUDED_KEYWORD",)


def test_search_query_keeps_explicit_source_order_and_resource_policy():
    from domain.media_workflows.models import SearchQuery

    query = SearchQuery("tv", 17, "Example", None, None, (0, 2), (), (), ("manual", "tg_public"), ("pan115",), ("share", "magnet"), False)

    assert query.requested_sources == ("manual", "tg_public")
    assert query.resource_kinds == ("share", "magnet")
    assert query.enable_rapid is False


def test_providerless_magnet_survives_source_policy_and_locked_hits_wait():
    from domain.media_workflows.models import MediaEvidence, ResourceHit
    from domain.media_workflows.policies import acquisition_mode

    evidence = MediaEvidence("Example", None, (), {}, 0.9, ())
    magnet = ResourceHit("magnet", "magnet", "ready", None, {}, "secret", evidence, None, None, ())
    pan115 = ResourceHit("share", "share", "ready", "pan115", {}, "secret", evidence, None, None, ())
    other = ResourceHit("other", "share", "ready", "quark", {}, "secret", evidence, None, None, ())
    locked = ResourceHit("locked", "unknown", "locked", None, {}, "secret", evidence, None, None, ())

    assert acquisition_mode(magnet) == "pan115_offline"
    assert acquisition_mode(pan115) == "pan115_receive"
    assert acquisition_mode(other, source_providers=("quark",)) is None
    assert acquisition_mode(other, enable_rapid=True, source_providers=("quark",)) == "rapid"
    assert acquisition_mode(other, enable_rapid=True, source_providers=()) is None
    assert acquisition_mode(locked, enable_rapid=True, source_providers=("pan115", "quark")) is None
    with pytest.raises(ValueError, match="provider_id"):
        ResourceHit("magnet", "magnet", "ready", "pan115", {}, "secret", evidence, None, None, ())
    with pytest.raises(ValueError, match="access_state"):
        ResourceHit("magnet", "magnet", "complete", None, {}, "secret", evidence, None, None, ())


def test_search_result_keeps_partial_diagnostics_and_disallows_aggregate_skipped():
    from domain.media_workflows.models import SearchResult, SourceOutcome

    skipped = SourceOutcome("manual", "skipped", (), 0, 0, False, "POLICY_FILTERED", None, {})
    partial = SourceOutcome("tg_public", "partial", (), 2, 1, True, None, None, {"channel": "TIMEOUT"})
    result = SearchResult((), "partial", (skipped, partial), True)

    assert result.outcomes[0].error_code == "POLICY_FILTERED"
    assert result.outcomes[1].channel_errors == {"channel": "TIMEOUT"}
    with pytest.raises(ValueError, match="status"):
        SearchResult((), "skipped", (skipped,), False)


def test_cloud_identity_preserves_large_string_ids():
    from domain.media_workflows.models import CloudEntry, DirectoryPage

    file_id = "0009007199254740993"
    entry = CloudEntry("binding", file_id, "0", "Example.mkv", False, 128, None, "pick", None)

    assert DirectoryPage((entry,), None, True).entries[0].file_id == file_id
    with pytest.raises(ValueError, match="file_id"):
        CloudEntry("binding", "", "0", "Example.mkv", False, 128, None, "pick", None)


def test_playback_target_repr_hides_sensitive_transport_details():
    from domain.media_workflows.models import PlaybackTarget

    target = PlaybackTarget("https://example.invalid/private-url", {"Cookie": "private-cookie"}, 30_000, True, True)

    assert "private-url" not in repr(target)
    assert "private-cookie" not in repr(target)


def test_acquisition_receipts_require_verified_output_and_keep_different_cardinality():
    from domain.media_workflows.models import CloudDownloadReceipt, CloudEntry, TransferReceipt

    first = CloudEntry("binding", "first", "0", "First.mkv", False, 128, None, None, None)
    second = CloudEntry("binding", "second", "0", "Second.mkv", False, 128, None, None, None)
    transfer = TransferReceipt("copy", "verified", None, first, None)
    download = CloudDownloadReceipt("magnet", "verified", "complete", "hash", "remote", (first, second), True, None)

    assert transfer.target == first
    assert download.targets == (first, second)
    with pytest.raises(ValueError, match="target"):
        TransferReceipt("copy", "verified", None, None, None)
    with pytest.raises(ValueError, match="output"):
        CloudDownloadReceipt("magnet", "verified", "complete", "hash", "remote", (first,), False, None)


def test_refresh_receipts_use_request_outcomes():
    from domain.media_workflows.models import RefreshReceipt

    assert RefreshReceipt("requested", None, False).state == "requested"
    with pytest.raises(ValueError, match="state"):
        RefreshReceipt("sent", None, False)


@pytest.mark.parametrize(
    ("module_name", "class_name", "methods"),
    [
        (
            "drive",
            "MediaDrivePort",
            {
                "verify_binding": ("binding_id",),
                "list_page": ("binding_id", "parent_id", "cursor", "page_size"),
                "stat": ("binding_id", "file_id"),
                "free_space_bytes": ("binding_id",),
                "mkdir": ("binding_id", "parent_id", "name", "operation_key"),
                "rename": ("binding_id", "file_id", "name", "operation_key"),
                "move": ("binding_id", "file_id", "parent_id", "operation_key"),
                "copy": ("binding_id", "file_id", "parent_id", "operation_key"),
                "delete": ("binding_id", "file_id", "operation_key"),
                "remove_empty_dir": ("binding_id", "file_id", "operation_key"),
                "resolve_playback": ("binding_id", "file_id", "user_agent"),
            },
        ),
        ("transfer", "TransferPort", {"ensure_submitted": ("request",), "reconcile": ("operation_key",), "request_cancel": ("operation_key",)}),
        ("cloud_download", "CloudDownloadPort", {"ensure_submitted": ("request",), "reconcile": ("operation_key",)}),
        ("resource_access", "ResourceAccessPort", {"resolve": ("hit", "operation_key", "max_points")}),
        ("search", "ResourceSearchPort", {"search": ("query",)}),
        ("search", "SearchSourcePort", {"discover": ("query", "keywords", "deadline_ms")}),
        ("library_refresh", "LibraryRefreshPort", {"refresh_library": ("event",)}),
        ("catalog", "ArtifactCatalogPort", {"resolve_artifact": ("artifact_id", "absolute_path")}),
    ],
)
def test_ports_expose_async_contracts_without_synthesized_behavior(module_name, class_name, methods):
    from importlib import import_module
    from inspect import iscoroutinefunction, signature
    from typing import get_type_hints

    from typing_extensions import get_protocol_members, is_protocol

    package = import_module("ports.media_workflows")
    module = import_module(f"ports.media_workflows.{module_name}")
    port = getattr(module, class_name)

    assert getattr(package, class_name) is port
    assert is_protocol(port)
    assert get_protocol_members(port) == methods.keys()
    for name, parameters in methods.items():
        method = getattr(port, name)
        assert iscoroutinefunction(method)
        assert tuple(signature(method).parameters) == ("self", *parameters)
        assert set(get_type_hints(method)) == {*parameters, "return"}
        if name == "resolve_artifact":
            from inspect import Parameter

            path = signature(method).parameters["absolute_path"]
            assert path.kind is Parameter.KEYWORD_ONLY and path.default is None


def test_imports_do_not_connect_write_files_or_start_tasks(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    script = """
import asyncio
import os
import sys

def deny_effect(*args, **kwargs):
    raise AssertionError("media contracts started an asyncio task during import")

asyncio.create_task = deny_effect
asyncio.BaseEventLoop.create_task = deny_effect

def audit(event, args):
    if event.startswith(("socket.", "sqlite3.connect")) or event in {"os.mkdir", "os.rename", "os.remove", "subprocess.Popen"}:
        raise AssertionError(f"media contracts triggered {event} during import")
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
        raise AssertionError("media contracts opened a file for writing during import")

sys.addaudithook(audit)
import domain.media_workflows.models
import domain.media_workflows.policies
import ports.media_workflows
assert not any(name.split(".")[0] in {"application", "core", "integrations", "services", "settings"} for name in sys.modules)
"""
    repo = Path(__file__).resolve().parents[3]
    completed = subprocess.run(
        [sys.executable, "-B", "-S", "-c", script],
        cwd=tmp_path,
        env=os.environ | {"PYTHONPATH": str(repo)},
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert list(tmp_path.iterdir()) == []
