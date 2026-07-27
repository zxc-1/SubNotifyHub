#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import os
import posixpath
import sys
from collections.abc import Awaitable, Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import OpenListTransferOperation
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListCapabilityGateway
from services.netdisk_rapid.openlist_client import OpenListHttpApiClient, OpenListStorageView
from services.netdisk_rapid.openlist_transfer_client import OpenListTransferClient, OpenListTransferTask
from services.netdisk_rapid.sanitization import redact_sensitive_text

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
        default=os.environ.get("NETDISK_RAPID_OPENLIST_BASE_URL", ""),
        help="PowerList base URL; defaults to NETDISK_RAPID_OPENLIST_BASE_URL",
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
    if args.command == "snapshot":
        report = await _collect_contract_report(api_client, capability_gateway)
        _write_report(Path(args.output), report)
        return {"ok": True, "command": "snapshot"}
    if args.command == "verify":
        baseline = load_baseline(args.baseline)
        report = await _collect_contract_report(api_client, capability_gateway)
        counts = verify_contract_report(live=report, baseline=baseline)
        return {"ok": True, "command": "verify", **counts}
    if args.command == "transfer":
        if transfer_client is None:
            raise ContractSmokeError("transfer client is unavailable")
        return await _execute_transfer(
            source=args.source,
            destination=args.destination,
            exercise_cancel_retry=bool(args.exercise_cancel_retry),
            api_client=api_client,
            transfer_client=transfer_client,
        )
    raise ContractSmokeError("unknown smoke command")


async def _collect_contract_report(api_client: Any, capability_gateway: Any) -> dict[str, object]:
    storages = await api_client.list_storages()
    driver_names = await api_client.list_driver_names()
    capabilities = await capability_gateway.get_capabilities(refresh=True)
    return build_contract_report(storages=storages, driver_names=driver_names, capabilities=capabilities)


async def _execute_transfer(
    *,
    source: str,
    destination: str,
    exercise_cancel_retry: bool,
    api_client: Any,
    transfer_client: Any,
) -> dict[str, object]:
    source_path = _absolute_path(source, label="source")
    destination_path = _absolute_path(destination, label="destination")
    source_parent = posixpath.dirname(source_path)
    file_name = posixpath.basename(source_path)
    size = await _verify_source_contract(api_client, source_path, source_parent, file_name)
    await _execute_task_lifecycle(
        transfer_client,
        source_path=source_path,
        destination_path=destination_path,
        exercise_cancel_retry=exercise_cancel_retry,
    )
    await _verify_destination_contract(api_client, destination_path, file_name, size)
    return {
        "ok": True,
        "command": "transfer",
        "source": source_path,
        "destination": destination_path,
        "file_name": file_name,
        "size": size,
        "list_ok": True,
        "get_ok": True,
        "link_ok": True,
        "copy_ok": True,
    }


async def _verify_source_contract(api_client: Any, source_path: str, source_parent: str, file_name: str) -> int:
    page = await api_client.list_path(source_parent)
    listed = next((item for item in page.items if isinstance(item, dict) and item.get("name") == file_name), None)
    if listed is None:
        raise ContractSmokeError("source file is not present in the parent listing")
    _file_item_size(listed, expected_name=file_name, error_message="parent listing contract is invalid")

    source_item = await api_client.get_path_item(source_path)
    size = _file_item_size(source_item, expected_name=file_name, error_message="source item contract is invalid")
    link = await api_client.get_link(source_path)
    if not str(getattr(link, "url", "") or "").strip():
        raise ContractSmokeError("source link contract is invalid")
    return size


async def _execute_task_lifecycle(
    transfer_client: Any,
    *,
    source_path: str,
    destination_path: str,
    exercise_cancel_retry: bool,
) -> None:
    operation = OpenListTransferOperation.COPY
    submission = await transfer_client.submit(operation, source_path, destination_path)
    task = submission.task
    if task is None:
        raise ContractSmokeError("copy task is required")
    task_id = str(task.task_id or "").strip()
    if not task_id:
        raise ContractSmokeError("copy task id is invalid")
    if not exercise_cancel_retry:
        await _poll_succeeded_task(transfer_client, operation, task_id)
        return
    if _safe_task_state(task) in _TERMINAL_TASK_STATES:
        raise ContractSmokeError("copy reached a terminal state before cancel; use a larger isolated fixture")
    await transfer_client.cancel(operation, task_id)
    await _poll_canceled_task(transfer_client, operation, task_id)
    await transfer_client.retry(operation, task_id)
    await _poll_retried_task(transfer_client, operation, task_id)


async def _verify_destination_contract(api_client: Any, destination_path: str, file_name: str, size: int) -> None:
    destination_file = posixpath.join(destination_path, file_name)
    destination_item = await api_client.get_path_item(destination_file)
    _file_item_size(
        destination_item,
        expected_name=file_name,
        expected_size=size,
        error_message="destination item contract is invalid",
    )


async def _poll_succeeded_task(
    transfer_client: Any,
    operation: OpenListTransferOperation,
    task_id: str,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> OpenListTransferTask:
    for attempt in range(_MAX_TASK_POLLS):
        task, state = await _task_info(transfer_client, operation, task_id)
        if task.succeeded:
            return task
        if state in _FAILED_TASK_STATES:
            raise ContractSmokeError(f"copy task failed: {state}")
        if state in _CANCELED_TASK_STATES:
            raise ContractSmokeError(f"copy task ended in safe state: {state}")
        if state not in _ACTIVE_TASK_STATES:
            raise ContractSmokeError("copy task state is invalid")
        if attempt + 1 < _MAX_TASK_POLLS:
            await sleep(_POLL_INTERVAL_SECONDS)
    raise ContractSmokeError("copy task polling deadline exceeded")


async def _poll_canceled_task(
    transfer_client: Any,
    operation: OpenListTransferOperation,
    task_id: str,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> OpenListTransferTask:
    for attempt in range(_MAX_TASK_POLLS):
        task, state = await _task_info(transfer_client, operation, task_id)
        if state in _CANCELED_TASK_STATES:
            return task
        if task.succeeded:
            raise ContractSmokeError("copy completed before cancel; use a larger isolated fixture")
        if state in _FAILED_TASK_STATES:
            raise ContractSmokeError(f"copy task failed: {state}")
        if state not in {"pending", "running", "canceling"}:
            raise ContractSmokeError("copy task state is invalid")
        if attempt + 1 < _MAX_TASK_POLLS:
            await sleep(_POLL_INTERVAL_SECONDS)
    raise ContractSmokeError("copy task polling deadline exceeded")


async def _poll_retried_task(
    transfer_client: Any,
    operation: OpenListTransferOperation,
    task_id: str,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> OpenListTransferTask:
    for attempt in range(_MAX_TASK_POLLS):
        task, state = await _task_info(transfer_client, operation, task_id)
        if task.succeeded:
            return task
        if state in _FAILED_TASK_STATES:
            raise ContractSmokeError(f"copy task failed: {state}")
        if state not in _CANCELED_TASK_STATES | _ACTIVE_TASK_STATES:
            raise ContractSmokeError("copy task state is invalid")
        if attempt + 1 < _MAX_TASK_POLLS:
            await sleep(_POLL_INTERVAL_SECONDS)
    raise ContractSmokeError("copy task polling deadline exceeded")


async def _task_info(
    transfer_client: Any,
    operation: OpenListTransferOperation,
    task_id: str,
) -> tuple[OpenListTransferTask, str]:
    task = await transfer_client.info(operation, task_id)
    if str(task.task_id or "").strip() != task_id:
        raise ContractSmokeError("copy task identity changed")
    return task, _safe_task_state(task)


async def _execute_with_http(args: argparse.Namespace, token: str) -> dict[str, object]:
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as http_client:
        api_client = OpenListHttpApiClient(base_url=args.base_url, token=token, http_client=http_client)
        capability_gateway = OpenListCapabilityGateway(api_client)
        transfer_client = OpenListTransferClient(base_url=args.base_url, token=token, http_client=http_client)
        return await execute_command(
            args,
            api_client=api_client,
            capability_gateway=capability_gateway,
            transfer_client=transfer_client,
        )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    token = os.environ.get("NETDISK_RAPID_OPENLIST_TOKEN", "").strip()
    args.base_url = str(args.base_url or "").strip().rstrip("/")
    if not args.base_url or not token:
        _print_error("CONFIGURATION_MISSING", "configuration is incomplete")
        return 2
    try:
        result = asyncio.run(_execute_with_http(args, token))
    except ContractSmokeError as exc:
        _print_error("CONTRACT_CHECK_FAILED", redact_sensitive_text(exc, extra_secrets=(token,)))
        return 1
    except NetdiskRapidError as exc:
        _print_error(exc.code, "PowerList contract request failed")
        return 1
    except Exception:
        _print_error("SMOKE_FAILED", "PowerList contract smoke failed")
        return 1
    print(json.dumps(_redact_output(result, token=token), ensure_ascii=False, sort_keys=True))
    return 0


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


def _write_report(path: Path, report: Mapping[str, object]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        raise ContractSmokeError("unable to write snapshot output") from exc


def _absolute_path(value: object, *, label: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or not value.startswith("/"):
        raise ContractSmokeError(f"{label} path must be an absolute PowerList path")
    if value == "/" or value.endswith("/") or posixpath.normpath(value) != value:
        raise ContractSmokeError(f"{label} path is invalid")
    if any(segment in {"", ".", ".."} for segment in value.split("/")[1:]):
        raise ContractSmokeError(f"{label} path is invalid")
    return value


def _non_negative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    return number if number >= 0 else None


def _file_item_size(
    item: object,
    *,
    expected_name: str,
    error_message: str,
    expected_size: int | None = None,
) -> int:
    if not isinstance(item, dict) or item.get("name") != expected_name or type(item.get("is_dir")) is not bool or item["is_dir"]:
        raise ContractSmokeError(error_message)
    size = item.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0 or (expected_size is not None and size != expected_size):
        raise ContractSmokeError(error_message)
    return size


def _safe_task_state(task: Any) -> str:
    state = str(getattr(task, "state", "") or "unknown").strip().lower()
    return state if state in _TERMINAL_TASK_STATES | {"pending", "running", "canceling", "failing", "waiting_retry", "before_retry"} else "unknown"


def _is_non_blank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _redact_output(value: object, *, token: str) -> object:
    if isinstance(value, str):
        return redact_sensitive_text(value, extra_secrets=(token,))
    if isinstance(value, list):
        return [_redact_output(item, token=token) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _redact_output(item, token=token) for key, item in value.items()}
    return value


def _print_error(code: str, message: object) -> None:
    payload = {"ok": False, "error": {"code": str(code), "message": str(message)}}
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True), file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
