#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities
from services.netdisk_rapid.openlist_client import OpenListStorageView

REQUIRED_POWERLIST_DRIVERS: frozenset[str] = frozenset(
    {
        "Quark",
        "UC",
        "BaiduShare2",
        "BaiduNetdisk",
        "123PanShare",
        "189Share",
        "189CloudPC",
        "ThunderShare",
        "ThunderBrowser",
        "PikPakShare",
        "AliyundriveShare",
        "AliyundriveOpen",
        "GuangYaPanShare",
        "GuangYaPan",
    }
)

_REPORT_KEYS = {"checked_at", "storages", "driver_names", "providers"}
_STORAGE_KEYS = {"id", "driver", "mount_path", "status"}
_PROVIDER_KEYS = {"provider", "configured", "temporary_storage", "ready"}
_MAX_TASK_POLLS = 120
_POLL_INTERVAL_SECONDS = 0.5
_TERMINAL_TASK_STATES = {"succeeded", "success", "failed", "errored", "canceled", "cancelled"}
_FAILED_TASK_STATES = {"failed", "errored"}
_CANCELED_TASK_STATES = {"canceled", "cancelled"}
_ACTIVE_TASK_STATES = {"pending", "running", "waiting_retry", "before_retry"}


class ContractSmokeError(RuntimeError):
    """A pre-whitelisted operator-facing smoke failure."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify PowerList's OpenList v4 contract")
    parser.add_argument(
        "--base-url",
        default="",
        help="Retired historical argument",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    snapshot = subparsers.add_parser("snapshot", help="Write a read-only safe contract baseline")
    snapshot.add_argument("--output", required=True)
    verify = subparsers.add_parser("verify", help="Verify live read-only contract state against a baseline")
    verify.add_argument("--baseline", required=True)
    transfer = subparsers.add_parser("transfer", help="Explicitly exercise fs read checks and one copy task")
    transfer.add_argument("--source", required=True)
    transfer.add_argument("--destination", required=True)
    transfer.add_argument("--exercise-cancel-retry", action="store_true")
    return parser


def build_contract_report(
    *,
    storages: Iterable[OpenListStorageView],
    driver_names: Iterable[str],
    capabilities: OpenListCapabilities,
) -> dict[str, object]:
    safe_storages = sorted(
        (
            {
                "id": storage.id,
                "driver": storage.driver,
                "mount_path": storage.mount_path,
                "status": storage.status,
            }
            for storage in storages
        ),
        key=lambda item: (str(item["driver"]), str(item["mount_path"]), int(item["id"]), str(item["status"])),
    )
    safe_providers = sorted(
        (
            {
                "provider": item.provider,
                "configured": item.configured,
                "temporary_storage": item.temporary_storage,
                "ready": item.ready,
            }
            for item in capabilities.providers
        ),
        key=lambda item: str(item["provider"]),
    )
    return {
        "checked_at": capabilities.checked_at.isoformat(),
        "storages": safe_storages,
        "driver_names": sorted({str(name).strip() for name in driver_names if str(name).strip()}),
        "providers": safe_providers,
    }


def load_baseline(path: str | Path) -> dict[str, object]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return _validated_report(payload, error_message="baseline is invalid")
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError, ContractSmokeError) as exc:
        raise ContractSmokeError("baseline is invalid") from exc


def verify_contract_report(*, live: Mapping[str, object], baseline: Mapping[str, object]) -> dict[str, int]:
    safe_live = _validated_report(live, error_message="live contract report is invalid")
    safe_baseline = _validated_report(baseline, error_message="baseline is invalid")

    live_driver_names = set(safe_live["driver_names"])
    missing_drivers = sorted(REQUIRED_POWERLIST_DRIVERS - live_driver_names)
    if missing_drivers:
        raise ContractSmokeError("missing required drivers: " + ", ".join(missing_drivers))

    live_storage_keys = {(item["id"], item["driver"], item["mount_path"], item["status"]) for item in safe_live["storages"]}
    missing_storages = [item for item in safe_baseline["storages"] if (item["id"], item["driver"], item["mount_path"], item["status"]) not in live_storage_keys]
    if missing_storages:
        summary = ", ".join(f"{item['driver']} {item['mount_path']} status={item['status']}" for item in missing_storages)
        raise ContractSmokeError("baseline storage drift: " + summary)

    working_115_open = [item for item in safe_live["storages"] if item["driver"] == "115 Open" and item["status"] == "work"]
    if len(working_115_open) != 1:
        raise ContractSmokeError("expected exactly one working 115 Open storage")

    return {"storages": len(safe_live["storages"]), "drivers": len(safe_live["driver_names"])}


async def execute_command(
    args: argparse.Namespace,
    *,
    api_client: Any,
    capability_gateway: Any,
    transfer_client: Any | None,
) -> dict[str, object]:
    del args, api_client, capability_gateway, transfer_client
    raise NetdiskRapidError("OPENLIST_RETIRED", "OpenList contract smoke is retired; use Python Rapid acceptance tests")


def main(argv: list[str] | None = None) -> int:
    del argv
    _print_error("OPENLIST_RETIRED", "OpenList execution is retired; use Python Rapid")
    return 1


def _validated_report(value: object, *, error_message: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != _REPORT_KEYS:
        raise ContractSmokeError(error_message)
    checked_at = value.get("checked_at")
    raw_storages = value.get("storages")
    raw_drivers = value.get("driver_names")
    raw_providers = value.get("providers")
    if not isinstance(checked_at, str) or not checked_at.strip():
        raise ContractSmokeError(error_message)
    if not isinstance(raw_storages, list) or not isinstance(raw_drivers, list) or not isinstance(raw_providers, list):
        raise ContractSmokeError(error_message)

    storages: list[dict[str, object]] = []
    for item in raw_storages:
        if not isinstance(item, Mapping) or set(item) != _STORAGE_KEYS:
            raise ContractSmokeError(error_message)
        storage_id = item.get("id")
        driver = item.get("driver")
        mount_path = item.get("mount_path")
        status = item.get("status")
        if (
            isinstance(storage_id, bool)
            or not isinstance(storage_id, int)
            or storage_id < 1
            or not _is_non_blank(driver)
            or not _is_non_blank(mount_path)
            or not _is_non_blank(status)
        ):
            raise ContractSmokeError(error_message)
        storages.append({"id": storage_id, "driver": driver.strip(), "mount_path": mount_path.strip(), "status": status.strip()})

    if any(not _is_non_blank(item) for item in raw_drivers):
        raise ContractSmokeError(error_message)
    driver_names = [item.strip() for item in raw_drivers]

    providers: list[dict[str, object]] = []
    for item in raw_providers:
        if not isinstance(item, Mapping) or set(item) != _PROVIDER_KEYS:
            raise ContractSmokeError(error_message)
        provider = item.get("provider")
        configured = item.get("configured")
        temporary_storage = item.get("temporary_storage")
        ready = item.get("ready")
        if not _is_non_blank(provider) or not all(isinstance(flag, bool) for flag in (configured, temporary_storage, ready)):
            raise ContractSmokeError(error_message)
        providers.append(
            {
                "provider": provider.strip(),
                "configured": configured,
                "temporary_storage": temporary_storage,
                "ready": ready,
            }
        )
    return {
        "checked_at": checked_at.strip(),
        "storages": storages,
        "driver_names": driver_names,
        "providers": providers,
    }


def _is_non_blank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _print_error(code: str, message: object) -> None:
    payload = {"ok": False, "error": {"code": str(code), "message": str(message)}}
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True), file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
