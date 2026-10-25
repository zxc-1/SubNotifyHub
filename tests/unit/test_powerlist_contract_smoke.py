from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

import pytest

from scripts import powerlist_contract_smoke as smoke
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListCapabilityGateway, OpenListProviderCapability
from services.netdisk_rapid.openlist_client import OpenListHttpApiClient, OpenListStorageView
from services.netdisk_rapid.openlist_transfer_client import OpenListTransferClient


class NoAccess:
    def __getattr__(self, name):
        pytest.fail(f"retired smoke accessed external dependency: {name}")

    def __call__(self, *args, **kwargs):
        pytest.fail("retired smoke constructed an HTTP client")


def command_args(command, tmp_path):
    return argparse.Namespace(
        command=command,
        base_url="https://powerlist.example",
        output=str(tmp_path / "snapshot.json"),
        baseline=str(tmp_path / "missing-baseline.json"),
        source="/source/movie.mkv",
        destination="/destination",
        exercise_cancel_retry=True,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["snapshot", "verify", "transfer"])
async def test_smoke_commands_retire_before_network_or_baseline_access(command, tmp_path):
    with pytest.raises(NetdiskRapidError) as error:
        await smoke.execute_command(
            command_args(command, tmp_path),
            api_client=NoAccess(),
            capability_gateway=NoAccess(),
            transfer_client=NoAccess(),
        )

    assert error.value.code == "OPENLIST_RETIRED"
    assert not (tmp_path / "snapshot.json").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["snapshot", "verify", "transfer"])
async def test_smoke_real_retired_boundaries_cannot_send_http(command, tmp_path):
    args = command_args(command, tmp_path)
    api = OpenListHttpApiClient(base_url=args.base_url, token="legacy-secret", http_client=NoAccess())
    gateway = OpenListCapabilityGateway(api)
    transfer = OpenListTransferClient(base_url=args.base_url, token="legacy-secret", http_client=NoAccess())

    with pytest.raises(NetdiskRapidError) as error:
        await smoke.execute_command(args, api_client=api, capability_gateway=gateway, transfer_client=transfer)

    assert error.value.code == "OPENLIST_RETIRED"
    assert "legacy-secret" not in str(error.value)
    assert not (tmp_path / "snapshot.json").exists()


@pytest.mark.parametrize("command", ["snapshot", "verify", "transfer"])
def test_smoke_cli_reports_retirement_without_token_configuration_or_http(command, tmp_path, monkeypatch, capsys):
    class NoEnvironment:
        def get(self, name, default=None):
            pytest.fail(f"retired smoke read configuration: {name}")

    from types import SimpleNamespace

    monkeypatch.setattr(smoke, "os", SimpleNamespace(environ=NoEnvironment()), raising=False)
    monkeypatch.setattr(smoke, "httpx", SimpleNamespace(AsyncClient=NoAccess()), raising=False)
    args = ["--base-url", "https://powerlist.example", command]
    args += {
        "snapshot": ["--output", str(tmp_path / "snapshot.json")],
        "verify": ["--baseline", str(tmp_path / "missing-baseline.json")],
        "transfer": ["--source", "/source/movie.mkv", "--destination", "/destination"],
    }[command]

    assert smoke.main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["error"]["code"] == "OPENLIST_RETIRED"
    assert not (tmp_path / "snapshot.json").exists()


def test_historical_report_uses_safe_model_whitelist():
    recorded = datetime(2026, 1, 1, tzinfo=UTC)
    report = smoke.build_contract_report(
        storages=[OpenListStorageView(17, "115 Open", "/history", "work")],
        driver_names=["Quark", "Quark"],
        capabilities=OpenListCapabilities("discovered", (OpenListProviderCapability("quark_share", True, True, "token=old-secret"),), recorded),
    )

    assert report == {
        "checked_at": recorded.isoformat(),
        "storages": [{"id": 17, "driver": "115 Open", "mount_path": "/history", "status": "work"}],
        "driver_names": ["Quark"],
        "providers": [{"provider": "quark_share", "configured": True, "temporary_storage": True, "ready": True}],
    }
    assert "old-secret" not in json.dumps(report)


@pytest.mark.parametrize(
    "payload",
    [
        "not-json token=secret",
        json.dumps({"checked_at": [], "storages": "addition=secret", "driver_names": [], "providers": []}),
        json.dumps({"checked_at": "now", "storages": [{"id": True}], "driver_names": [], "providers": []}),
    ],
)
def test_historical_baseline_remains_untrusted_and_redacted(tmp_path, payload):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(payload, encoding="utf-8")

    with pytest.raises(smoke.ContractSmokeError) as error:
        smoke.load_baseline(baseline)

    assert str(error.value) == "baseline is invalid"
    assert "secret" not in str(error.value)
