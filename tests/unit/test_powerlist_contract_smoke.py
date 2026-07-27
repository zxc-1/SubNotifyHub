from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from scripts import powerlist_contract_smoke as smoke
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import OpenListTransferOperation
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListProviderCapability
from services.netdisk_rapid.openlist_client import OpenListLink, OpenListPage, OpenListStorageView
from services.netdisk_rapid.openlist_transfer_client import OpenListTransferSubmission, OpenListTransferTask
from services.netdisk_rapid.provider_registry import dynamic_openlist_provider_specs


def _capabilities() -> OpenListCapabilities:
    return OpenListCapabilities(
        "discovered",
        tuple(OpenListProviderCapability(spec.name, True, True, "token=provider-secret") for spec in dynamic_openlist_provider_specs()),
        datetime(2026, 7, 27, 12, 0, tzinfo=UTC),
    )


def _storages(*, target_count: int = 1, target_status: str = "work") -> tuple[OpenListStorageView, ...]:
    values = [OpenListStorageView(10, "Quark", "/quark", "work")]
    values.extend(OpenListStorageView(20 + index, "115 Open", f"/115-{index}", target_status) for index in range(target_count))
    return tuple(values)


def _report(
    *,
    storages: tuple[OpenListStorageView, ...] | None = None,
    driver_names: frozenset[str] | set[str] | tuple[str, ...] | None = None,
) -> dict[str, object]:
    return smoke.build_contract_report(
        storages=storages if storages is not None else _storages(),
        driver_names=driver_names if driver_names is not None else smoke.REQUIRED_POWERLIST_DRIVERS,
        capabilities=_capabilities(),
    )


def test_required_powerlist_drivers_are_fixed_and_include_guangya_contract() -> None:
    assert smoke.REQUIRED_POWERLIST_DRIVERS == frozenset(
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


def test_build_contract_report_has_strict_whitelist_and_no_sensitive_payload() -> None:
    report = _report(storages=(OpenListStorageView(1, "115 Open", "/115", "work"),))

    assert set(report) == {"checked_at", "storages", "driver_names", "providers"}
    assert report["storages"] == [{"id": 1, "driver": "115 Open", "mount_path": "/115", "status": "work"}]
    assert report["driver_names"] == sorted(smoke.REQUIRED_POWERLIST_DRIVERS)
    assert all(set(item) == {"provider", "configured", "temporary_storage", "ready"} for item in report["providers"])
    payload = json.dumps(report, ensure_ascii=False).lower()
    for forbidden in ("token", "addition", "download.example", "authorization", "header", "body", "provider-secret"):
        assert forbidden not in payload


def test_verify_rejects_missing_guangya_driver_with_safe_message() -> None:
    baseline = _report()
    live = _report(driver_names=smoke.REQUIRED_POWERLIST_DRIVERS - {"GuangYaPanShare"})

    with pytest.raises(smoke.ContractSmokeError) as exc_info:
        smoke.verify_contract_report(live=live, baseline=baseline)

    message = str(exc_info.value)
    assert "GuangYaPanShare" in message
    assert "token" not in message.lower()
    assert "addition" not in message.lower()


def test_verify_rejects_baseline_storage_status_drift_without_dumping_ids_or_payload() -> None:
    baseline = _report(storages=(OpenListStorageView(99, "Quark", "/quark", "work"), OpenListStorageView(2, "115 Open", "/115", "work")))
    live = _report(storages=(OpenListStorageView(99, "Quark", "/quark", "disabled"), OpenListStorageView(2, "115 Open", "/115", "work")))

    with pytest.raises(smoke.ContractSmokeError) as exc_info:
        smoke.verify_contract_report(live=live, baseline=baseline)

    message = str(exc_info.value)
    assert "Quark" in message
    assert "/quark" in message
    assert "work" in message
    assert "99" not in message
    assert "addition" not in message.lower()


@pytest.mark.parametrize("target_count", [0, 2])
def test_verify_requires_exactly_one_working_115_open(target_count: int) -> None:
    baseline = _report(storages=(OpenListStorageView(10, "Quark", "/quark", "work"),))
    live = _report(storages=_storages(target_count=target_count))

    with pytest.raises(smoke.ContractSmokeError, match="exactly one working 115 Open"):
        smoke.verify_contract_report(live=live, baseline=baseline)


@pytest.mark.parametrize(
    "payload",
    [
        "not-json token=secret",
        json.dumps({"checked_at": [], "storages": "addition=secret", "driver_names": [], "providers": []}),
        json.dumps({"checked_at": "now", "storages": [{"id": True}], "driver_names": [], "providers": []}),
    ],
)
def test_load_baseline_treats_file_as_untrusted_and_never_echoes_contents(tmp_path: Path, payload: str) -> None:
    baseline = tmp_path / "baseline.json"
    baseline.write_text(payload, encoding="utf-8")

    with pytest.raises(smoke.ContractSmokeError) as exc_info:
        smoke.load_baseline(baseline)

    message = str(exc_info.value)
    assert message == "baseline is invalid"
    assert "secret" not in message
    assert "addition" not in message


class FakeCapabilityGateway:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    async def get_capabilities(self, refresh: bool = False) -> OpenListCapabilities:
        assert refresh is True
        self.calls.append("capabilities")
        return _capabilities()


class FakeApiClient:
    def __init__(
        self,
        calls: list[str],
        *,
        listing_item: dict[str, object] | None = None,
        source_item: dict[str, object] | None = None,
        destination_item: dict[str, object] | None = None,
    ) -> None:
        self.calls = calls
        self.listing_item = listing_item or {"name": "Movie.mkv", "size": 10, "is_dir": False}
        self.source_item = source_item or {"name": "Movie.mkv", "size": 10, "is_dir": False, "addition": "must-not-escape"}
        self.destination_item = destination_item or {"name": "Movie.mkv", "size": 10, "is_dir": False, "addition": "must-not-escape"}

    async def list_storages(self) -> tuple[OpenListStorageView, ...]:
        self.calls.append("list_storages")
        return _storages()

    async def list_driver_names(self) -> tuple[str, ...]:
        self.calls.append("list_driver_names")
        return tuple(smoke.REQUIRED_POWERLIST_DRIVERS)

    async def create_storage(self, **_kwargs: Any) -> int:
        raise AssertionError("snapshot/verify must not create storage")

    async def delete_storage(self, _storage_id: int) -> None:
        raise AssertionError("snapshot/verify must not delete storage")

    async def list_path(self, path: str, **_kwargs: Any) -> OpenListPage:
        self.calls.append(f"list:{path}")
        return OpenListPage(items=(self.listing_item,), page=1, per_page=100, total=1)

    async def get_path_item(self, path: str) -> dict[str, object]:
        self.calls.append(f"get:{path}")
        return dict(self.source_item if path.startswith("/source/") else self.destination_item)

    async def get_link(self, path: str) -> OpenListLink:
        self.calls.append(f"link:{path}")
        return OpenListLink("https://download.example/file?token=link-secret", {"Authorization": "Bearer link-secret"})


@pytest.mark.asyncio
async def test_snapshot_and_verify_only_use_readonly_contract_calls(tmp_path: Path) -> None:
    calls: list[str] = []
    api = FakeApiClient(calls)
    gateway = FakeCapabilityGateway(calls)
    output = tmp_path / "baseline.json"
    snapshot_args = smoke.build_parser().parse_args(["snapshot", "--output", str(output)])

    snapshot_result = await smoke.execute_command(snapshot_args, api_client=api, capability_gateway=gateway, transfer_client=None)

    assert snapshot_result == {"ok": True, "command": "snapshot"}
    assert calls == ["list_storages", "list_driver_names", "capabilities"]
    assert "addition" not in output.read_text(encoding="utf-8").lower()

    calls.clear()
    verify_args = smoke.build_parser().parse_args(["verify", "--baseline", str(output)])
    verify_result = await smoke.execute_command(verify_args, api_client=api, capability_gateway=gateway, transfer_client=None)

    assert verify_result == {"ok": True, "command": "verify", "storages": 2, "drivers": len(smoke.REQUIRED_POWERLIST_DRIVERS)}
    assert calls == ["list_storages", "list_driver_names", "capabilities"]


def _task(task_id: str, state: str) -> OpenListTransferTask:
    return OpenListTransferTask(task_id=task_id, state=state, status=state, progress=100 if state == "succeeded" else 0, total_bytes=10)


_DEFAULT_SUBMISSION_TASK = object()


class FakeTransferClient:
    def __init__(
        self,
        *,
        info_states: list[str],
        submission_task: OpenListTransferTask | None | object = _DEFAULT_SUBMISSION_TASK,
        info_task_ids: list[str] | None = None,
    ) -> None:
        self.info_states = list(info_states)
        self.submission_task = _task("copy-task-1", "pending") if submission_task is _DEFAULT_SUBMISSION_TASK else submission_task
        self.info_task_ids = list(info_task_ids or [])
        self.calls: list[tuple[object, ...]] = []

    async def submit(
        self,
        operation: OpenListTransferOperation,
        source_path: str,
        destination_dir: str,
    ) -> OpenListTransferSubmission:
        self.calls.append(("submit", operation, source_path, destination_dir))
        assert self.submission_task is None or isinstance(self.submission_task, OpenListTransferTask)
        return OpenListTransferSubmission(self.submission_task)

    async def info(self, operation: OpenListTransferOperation, task_id: str) -> OpenListTransferTask:
        self.calls.append(("info", operation, task_id))
        response_task_id = self.info_task_ids.pop(0) if self.info_task_ids else task_id
        return _task(response_task_id, self.info_states.pop(0))

    async def cancel(self, operation: OpenListTransferOperation, task_id: str) -> None:
        self.calls.append(("cancel", operation, task_id))

    async def retry(self, operation: OpenListTransferOperation, task_id: str) -> None:
        self.calls.append(("retry", operation, task_id))


@pytest.mark.asyncio
async def test_only_transfer_runs_fs_checks_and_copy_without_exposing_link_material() -> None:
    calls: list[str] = []
    api = FakeApiClient(calls)
    transfer = FakeTransferClient(info_states=["succeeded"])
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    result = await smoke.execute_command(
        args,
        api_client=api,
        capability_gateway=FakeCapabilityGateway(calls),
        transfer_client=transfer,
    )

    assert calls == ["list:/source", "get:/source/Movie.mkv", "link:/source/Movie.mkv", "get:/115/Movie.mkv"]
    assert transfer.calls == [
        ("submit", OpenListTransferOperation.COPY, "/source/Movie.mkv", "/115"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
    ]
    assert result == {
        "ok": True,
        "command": "transfer",
        "source": "/source/Movie.mkv",
        "destination": "/115",
        "file_name": "Movie.mkv",
        "size": 10,
        "list_ok": True,
        "get_ok": True,
        "link_ok": True,
        "copy_ok": True,
    }
    payload = json.dumps(result).lower()
    for forbidden in ("link-secret", "download.example", "authorization", "header", "addition"):
        assert forbidden not in payload


@pytest.mark.asyncio
async def test_transfer_requires_async_task_and_never_skips_info() -> None:
    calls: list[str] = []
    transfer = FakeTransferClient(info_states=[], submission_task=None)
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    with pytest.raises(smoke.ContractSmokeError, match="copy task is required"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=transfer,
        )

    assert all(call[0] != "info" for call in transfer.calls)
    assert "get:/115/Movie.mkv" not in calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "listing_item",
    [
        {"name": "Movie.mkv", "size": 10},
        {"name": "Movie.mkv", "size": 10, "is_dir": 0},
        {"name": "Movie.mkv", "size": 10, "is_dir": True},
    ],
)
async def test_transfer_rejects_non_file_parent_listing_contract(listing_item: dict[str, object]) -> None:
    calls: list[str] = []
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    with pytest.raises(smoke.ContractSmokeError, match="parent listing contract is invalid"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls, listing_item=listing_item),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=FakeTransferClient(info_states=["succeeded"]),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source_item",
    [
        {"name": "Other.mkv", "size": 10, "is_dir": False},
        {"name": "Movie.mkv", "size": 10},
        {"name": "Movie.mkv", "size": 10, "is_dir": 0},
        {"name": "Movie.mkv", "size": 10, "is_dir": True},
        {"name": "Movie.mkv", "size": -1, "is_dir": False},
    ],
)
async def test_transfer_rejects_invalid_source_item_contract(source_item: dict[str, object]) -> None:
    calls: list[str] = []
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    with pytest.raises(smoke.ContractSmokeError, match="source item contract is invalid"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls, source_item=source_item),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=FakeTransferClient(info_states=["succeeded"]),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "destination_item",
    [
        {"name": "Other.mkv", "size": 10, "is_dir": False},
        {"name": "Movie.mkv", "size": 10},
        {"name": "Movie.mkv", "size": 10, "is_dir": 0},
        {"name": "Movie.mkv", "size": 10, "is_dir": True},
        {"name": "Movie.mkv", "size": 9, "is_dir": False},
    ],
)
async def test_transfer_rejects_invalid_destination_item_contract(destination_item: dict[str, object]) -> None:
    calls: list[str] = []
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    with pytest.raises(smoke.ContractSmokeError, match="destination item contract is invalid"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls, destination_item=destination_item),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=FakeTransferClient(info_states=["succeeded"]),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("initial_state", ["succeeded", "canceled", "failed"])
async def test_cancel_retry_rejects_terminal_submission_before_cancel(initial_state: str) -> None:
    calls: list[str] = []
    transfer = FakeTransferClient(info_states=[], submission_task=_task("copy-task-1", initial_state))
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115", "--exercise-cancel-retry"])

    with pytest.raises(smoke.ContractSmokeError, match="use a larger isolated fixture"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=transfer,
        )

    assert all(call[0] != "cancel" for call in transfer.calls)


@pytest.mark.asyncio
async def test_transfer_rejects_info_task_identity_drift() -> None:
    calls: list[str] = []
    transfer = FakeTransferClient(info_states=["succeeded"], info_task_ids=["other-task"])
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    with pytest.raises(smoke.ContractSmokeError, match="copy task identity changed"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=transfer,
        )


@pytest.mark.asyncio
async def test_transfer_polls_non_terminal_states_until_succeeded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke, "_POLL_INTERVAL_SECONDS", 0)
    calls: list[str] = []
    transfer = FakeTransferClient(info_states=["pending", "running", "succeeded"])
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    result = await smoke.execute_command(
        args,
        api_client=FakeApiClient(calls),
        capability_gateway=FakeCapabilityGateway(calls),
        transfer_client=transfer,
    )

    assert result["copy_ok"] is True
    assert len([call for call in transfer.calls if call[0] == "info"]) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["failed", "errored"])
async def test_transfer_fails_immediately_on_failed_task_state(state: str) -> None:
    calls: list[str] = []
    transfer = FakeTransferClient(info_states=[state])
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    with pytest.raises(smoke.ContractSmokeError, match=f"copy task failed: {state}"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=transfer,
        )

    assert len([call for call in transfer.calls if call[0] == "info"]) == 1


@pytest.mark.asyncio
async def test_transfer_polling_deadline_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke, "_MAX_TASK_POLLS", 3)
    monkeypatch.setattr(smoke, "_POLL_INTERVAL_SECONDS", 0)
    calls: list[str] = []
    transfer = FakeTransferClient(info_states=["running", "running", "running"])
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    with pytest.raises(smoke.ContractSmokeError, match="copy task polling deadline exceeded"):
        await smoke.execute_command(
            args,
            api_client=FakeApiClient(calls),
            capability_gateway=FakeCapabilityGateway(calls),
            transfer_client=transfer,
        )

    assert len([call for call in transfer.calls if call[0] == "info"]) == 3


@pytest.mark.asyncio
async def test_transfer_cancel_and_retry_use_the_same_task_id() -> None:
    calls: list[str] = []
    transfer = FakeTransferClient(info_states=["canceling", "canceled", "canceled", "waiting_retry", "before_retry", "running", "succeeded"])
    args = smoke.build_parser().parse_args(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115", "--exercise-cancel-retry"])

    result = await smoke.execute_command(
        args,
        api_client=FakeApiClient(calls),
        capability_gateway=FakeCapabilityGateway(calls),
        transfer_client=transfer,
    )

    task_calls = [call for call in transfer.calls if call[0] in {"cancel", "retry", "info"}]
    assert task_calls == [
        ("cancel", OpenListTransferOperation.COPY, "copy-task-1"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
        ("retry", OpenListTransferOperation.COPY, "copy-task-1"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
        ("info", OpenListTransferOperation.COPY, "copy-task-1"),
    ]
    assert result["copy_ok"] is True


def test_main_missing_configuration_returns_exit_2_without_secret_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.delenv("NETDISK_RAPID_OPENLIST_BASE_URL", raising=False)
    monkeypatch.delenv("NETDISK_RAPID_OPENLIST_TOKEN", raising=False)

    exit_code = smoke.main(["snapshot", "--output", str(tmp_path / "baseline.json")])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert "configuration is incomplete" in captured.err
    assert "token=" not in captured.err.lower()


def test_main_domain_failure_prints_only_safe_whitelist_error(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    secret = "token-super-secret"
    monkeypatch.setenv("NETDISK_RAPID_OPENLIST_BASE_URL", "https://powerlist.invalid")
    monkeypatch.setenv("NETDISK_RAPID_OPENLIST_TOKEN", secret)

    async def _fail(_args: Any, _token: str) -> dict[str, object]:
        raise NetdiskRapidError(
            "OPENLIST_API_FAILED",
            f"{secret} addition=private https://download.example/file Authorization Bearer header body",
        )

    monkeypatch.setattr(smoke, "_execute_with_http", _fail)

    exit_code = smoke.main(["verify", "--baseline", "/tmp/baseline.json"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert "OPENLIST_API_FAILED" in captured.err
    for forbidden in (secret, "addition", "download.example", "authorization", "bearer", "header", "body"):
        assert forbidden not in captured.err.lower()


def test_main_transfer_success_prints_only_safe_whitelist_report(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    secret = "token-super-secret"
    monkeypatch.setenv("NETDISK_RAPID_OPENLIST_BASE_URL", "https://powerlist.invalid")
    monkeypatch.setenv("NETDISK_RAPID_OPENLIST_TOKEN", secret)

    async def _success(_args: Any, _token: str) -> dict[str, object]:
        return {
            "ok": True,
            "command": "transfer",
            "source": f"/source/{secret}/Movie.mkv",
            "destination": "/115",
            "file_name": "Movie.mkv",
            "size": 10,
            "list_ok": True,
            "get_ok": True,
            "link_ok": True,
            "copy_ok": True,
        }

    monkeypatch.setattr(smoke, "_execute_with_http", _success)

    exit_code = smoke.main(["transfer", "--source", "/source/Movie.mkv", "--destination", "/115"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.err == ""
    assert json.loads(captured.out)["copy_ok"] is True
    for forbidden in (secret, "addition", "download.example", "authorization", "bearer", "header", "body"):
        assert forbidden not in captured.out.lower()


def test_parser_has_no_token_argument_recursively() -> None:
    def all_option_strings(parser: Any) -> set[str]:
        result = {option for action in parser._actions for option in action.option_strings}
        for action in parser._actions:
            choices = getattr(action, "choices", None)
            if isinstance(choices, dict):
                for child in choices.values():
                    result.update(all_option_strings(child))
        return result

    option_strings = all_option_strings(smoke.build_parser())
    assert "--token" not in option_strings
