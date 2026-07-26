from __future__ import annotations

from dataclasses import fields
from inspect import signature
from pathlib import Path

from services.admin_config.field_registry import FIELD_REGISTRY
from services.netdisk_rapid.api_schemas import RapidTaskCreateRequest
from services.netdisk_rapid.factory import NetdiskRapidRuntimeConfig
from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import BatchTaskRecord, TransferTaskPatch, TransferTaskRecord
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory
from services.netdisk_rapid.targets import pan115, pan115_open
from settings.cloud115 import Cloud115Settings

ROOT = Path(__file__).resolve().parents[2]

REMOVED_MODULES = (
    "services/netdisk_rapid/fallback_planner.py",
    "services/netdisk_rapid/native_probe.py",
    "services/netdisk_rapid/native_probes/__init__.py",
    "services/netdisk_rapid/openlist_move_client.py",
    "services/netdisk_rapid/openlist_move_executor.py",
    "services/netdisk_rapid/source_readers/__init__.py",
    "services/netdisk_rapid/source_readers/pan115.py",
    "services/netdisk_rapid/source_readers/pan115_android_direct.py",
    "services/netdisk_rapid/target_adapter_specs.py",
    "services/netdisk_rapid/target_capabilities.py",
    "services/netdisk_rapid/targets/base.py",
    "services/netdisk_rapid/upload_fallback.py",
    "services/netdisk_rapid/upload_uploader.py",
    "services/netdisk_rapid/usecase.py",
)

REMOVED_OPTION_FIELDS = {
    "allow_hybrid_hash",
    "hybrid_max_bytes",
    "allow_upload_fallback",
    "upload_fallback_enabled",
    "upload_fallback_max_bytes",
    "upload_fallback_confirm",
    "upload_fallback_confirmed",
    "single_confirm_max_bytes",
    "skip_confirm_gate",
    "openlist_move_confirmed",
    "openlist_move_task_id",
    "openlist_move_source_path",
    "openlist_move_target_path",
    "openlist_move_retry_requested",
}

REMOVED_ENV_KEYS = {
    "NETDISK_RAPID_ALLOW_HYBRID_HASH",
    "NETDISK_RAPID_HYBRID_MAX_BYTES",
    "NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED",
    "NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES",
    "NETDISK_RAPID_UPLOAD_FALLBACK_CONFIRM",
    "NETDISK_RAPID_SINGLE_CONFIRM_MAX_BYTES",
}

REMOVED_ADMIN_FIELDS = {
    "rapid_allow_hybrid_hash",
    "rapid_hybrid_max_bytes",
    "rapid_upload_fallback_enabled",
    "rapid_upload_fallback_max_bytes",
    "rapid_upload_fallback_confirm",
    "rapid_single_confirm_max_bytes",
}


def _field_names(record_type: type) -> set[str]:
    return {field.name for field in fields(record_type)}


def test_obsolete_rapid_pipeline_modules_are_deleted() -> None:
    remaining = [path for path in REMOVED_MODULES if (ROOT / path).exists()]
    assert remaining == []
    assert (ROOT / "services/netdisk_rapid/execution.py").is_file()


def test_production_runtime_exposes_no_sdk_upload_fallback() -> None:
    assert not hasattr(NetdiskRapidRuntimeFactory, "upload_fallback")

    from services.netdisk_rapid import runtime_factory

    assert not hasattr(runtime_factory, "_RuntimeUploadFallback")
    assert not hasattr(pan115, "Pan115NormalUploadStrategy")
    assert not hasattr(pan115_open, "Pan115OpenUploadStrategy")

    from services.netdisk_rapid import models, range_reader

    assert not hasattr(models, "NativeProbeResult")
    assert not hasattr(range_reader, "PreflightDownload")


def test_material_resolver_is_metadata_only() -> None:
    parameters = signature(RapidMaterialResolver).parameters
    assert "allow_hybrid_hash" not in parameters
    assert "hybrid_max_bytes" not in parameters
    assert "chunk_size" not in parameters
    assert not hasattr(RapidMaterialResolver, "_hash_stream")


def test_new_task_contract_has_no_removed_operational_options() -> None:
    assert REMOVED_OPTION_FIELDS.isdisjoint(RapidTaskCreateRequest.model_fields)
    assert REMOVED_OPTION_FIELDS.isdisjoint(_field_names(NetdiskRapidRuntimeConfig))
    assert REMOVED_OPTION_FIELDS.isdisjoint(_field_names(TransferTaskRecord))
    assert REMOVED_OPTION_FIELDS.isdisjoint(_field_names(TransferTaskPatch))
    assert REMOVED_OPTION_FIELDS.isdisjoint(_field_names(BatchTaskRecord))

    from services.netdisk_rapid import options

    assert not hasattr(options, "RapidOptions")


def test_removed_settings_are_not_advertised() -> None:
    assert REMOVED_ENV_KEYS.isdisjoint(Cloud115Settings.__annotations__)
    assert REMOVED_ADMIN_FIELDS.isdisjoint(FIELD_REGISTRY["cloud115"])

    registry_source = (ROOT / "frontend/src/features/config/fieldRegistry.ts").read_text(encoding="utf-8")
    for field_name in REMOVED_ADMIN_FIELDS:
        assert field_name not in registry_source
