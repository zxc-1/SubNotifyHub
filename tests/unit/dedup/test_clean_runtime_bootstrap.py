from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import Request


@pytest.fixture(autouse=True)
def _reset_dedup_runtime_state() -> None:
    from services.dedup import bootstrap
    from services.dedup.services import scanner as scanner_module

    bootstrap.reset_clean_runtime()
    scanner_module.reset_media_scanner()
    yield
    scanner_module.reset_media_scanner()
    bootstrap.reset_clean_runtime()


def test_runtime_bootstrap_installs_plan_service_and_executor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.dedup import bootstrap
    from services.dedup.services.clean_executor import get_clean_executor
    from services.dedup.services.clean_plan_service import get_clean_plan_service
    from services.dedup.services.index_service import get_index_service

    monkeypatch.setenv("DEDUP_STRM_ROOTS", str(tmp_path / "media"))
    monkeypatch.setenv("DEDUP_QUARANTINE_ROOT", str(tmp_path / "quarantine"))
    (tmp_path / "media").mkdir()
    (tmp_path / "quarantine").mkdir()

    bootstrap.reset_clean_runtime()
    runtime = bootstrap.init_clean_runtime(db_path=tmp_path / "scan_history.db", force=True)

    assert runtime.plan_service is get_clean_plan_service()
    assert runtime.executor is get_clean_executor()
    assert runtime.index is get_index_service()
    assert runtime.plan_service is not None
    assert runtime.executor is not None
    assert runtime.quarantine_root == str(tmp_path / "quarantine")


def test_runtime_identity_is_shared_with_scanner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.dedup import bootstrap
    from services.dedup.services import scanner as scanner_module

    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    bootstrap.reset_clean_runtime()
    monkeypatch.setattr(scanner_module, "_media_scanner", None)

    runtime = bootstrap.init_clean_runtime(
        db_path=tmp_path / "scan_history.db",
        force=True,
        strm_roots=[media_root],
        quarantine_root=quarantine_root,
        account_identity="account-runtime",
        remote=object(),
    )
    monkeypatch.setattr(scanner_module, "_runtime_account_identity", lambda: "account-config-new")

    scanner = scanner_module.MediaScanner(
        task_store=object(),
        quality_scorer=object(),
        incremental_store=object(),
    )

    assert runtime.account_identity == "account-runtime"
    assert scanner._account_identity == "account-runtime"
    assert scanner._provenance_resolver._account_identity == "account-runtime"
    assert scanner._strm_catalog_builder._account_identity == "account-runtime"
    assert scanner._strm_catalog_builder.roots == (media_root,)


def test_runtime_cache_key_includes_strm_and_quarantine_roots(tmp_path: Path) -> None:
    from services.dedup import bootstrap

    media_a = tmp_path / "media-a"
    media_b = tmp_path / "media-b"
    quarantine_a = tmp_path / "quarantine-a"
    quarantine_b = tmp_path / "quarantine-b"
    for path in (media_a, media_b, quarantine_a, quarantine_b):
        path.mkdir()

    bootstrap.reset_clean_runtime()
    first = bootstrap.init_clean_runtime(
        db_path=tmp_path / "scan_history.db",
        strm_roots=[media_a],
        quarantine_root=quarantine_a,
        account_identity="account-a",
        remote=object(),
    )
    second = bootstrap.init_clean_runtime(
        db_path=tmp_path / "scan_history.db",
        strm_roots=[media_b],
        quarantine_root=quarantine_b,
        account_identity="account-a",
        remote=object(),
    )

    assert second is not first
    assert second.strm_roots == (str(media_b),)
    assert second.quarantine_root == str(quarantine_b)


def test_reset_clients_rebuilds_clean_runtime_and_scanner_with_new_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.dedup import bootstrap
    from services.dedup.services import scanner as scanner_module

    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir()
    quarantine_root.mkdir()
    current = {"identity": "account-a", "remote": object()}
    monkeypatch.setattr(bootstrap, "_default_account_identity", lambda: current["identity"])
    monkeypatch.setattr(bootstrap, "get_cloud115_file_ops", lambda: current["remote"])
    bootstrap.reset_clean_runtime()
    monkeypatch.setattr(scanner_module, "_media_scanner", None)

    first_runtime = bootstrap.init_clean_runtime(
        db_path=tmp_path / "scan_history.db",
        force=True,
        strm_roots=[media_root],
        quarantine_root=quarantine_root,
    )
    first_scanner = scanner_module.get_media_scanner()

    current = {"identity": "account-b", "remote": object()}
    rebuilt_runtime = bootstrap.reset_clients()
    second_scanner = scanner_module.get_media_scanner()

    assert rebuilt_runtime is bootstrap.get_clean_runtime()
    assert rebuilt_runtime is not first_runtime
    assert rebuilt_runtime.account_identity == "account-b"
    assert rebuilt_runtime.executor._remote is current["remote"]
    assert second_scanner is not first_scanner
    assert second_scanner._account_identity == "account-b"


def test_reset_clients_does_not_republish_old_runtime_when_rebuild_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.dedup import bootstrap
    from services.dedup.services.clean_executor import get_clean_executor
    from services.dedup.services.clean_plan_service import get_clean_plan_service

    runtime = bootstrap.init_clean_runtime(
        db_path=tmp_path / "scan_history.db",
        force=True,
        strm_roots=[tmp_path / "media"],
        quarantine_root=tmp_path / "quarantine",
        account_identity="account-a",
        remote=object(),
    )
    monkeypatch.setattr(bootstrap, "get_client_registry", lambda: type("Registry", (), {"reset": lambda self: None})())

    def _fail_rebuild(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise RuntimeError("rebuild failed")

    monkeypatch.setattr(bootstrap, "init_clean_runtime", _fail_rebuild)

    with pytest.raises(RuntimeError, match="rebuild failed"):
        bootstrap.reset_clients()

    assert bootstrap.get_clean_runtime() is not runtime
    assert bootstrap.get_clean_runtime() is None
    assert get_clean_plan_service() is None
    assert get_clean_executor() is None


def test_reset_media_scanner_cancels_active_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.dedup.services import scanner as scanner_module

    class _Task:
        cancelled = False

        def done(self) -> bool:
            return False

        def cancel(self) -> None:
            self.cancelled = True

    class _PauseEvent:
        released = False

        def set(self) -> None:
            self.released = True

    task = _Task()
    pause_event = _PauseEvent()
    old_scanner = type(
        "OldScanner",
        (),
        {
            "_running_tasks": {"scan-1": task},
            "_cancel_flags": {"scan-1": False},
            "_pause_events": {"scan-1": pause_event},
        },
    )()
    monkeypatch.setattr(scanner_module, "_media_scanner", old_scanner)

    scanner_module.reset_media_scanner()

    assert scanner_module._media_scanner is None
    assert old_scanner._cancel_flags["scan-1"] is True
    assert pause_event.released is True
    assert task.cancelled is True


def test_reset_media_scanner_drops_partial_singleton_without_assuming_internal_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.dedup.services import scanner as scanner_module

    old_scanner = object()
    monkeypatch.setattr(scanner_module, "_media_scanner", old_scanner)

    scanner_module.reset_media_scanner()

    assert scanner_module._media_scanner is None


def test_single_file_clean_returns_unavailable_without_legacy_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    import services.dedup as dedup_module
    from admin.routes_base import get_admin_user
    from core.bootstrap import create_app
    from services.dedup.api import files as files_api
    from services.dedup.api.base import get_admin_user as get_dedup_admin_user

    monkeypatch.setattr(files_api, "get_clean_plan_service", lambda: None)
    monkeypatch.setattr(
        dedup_module,
        "get_file_ops_service",
        lambda: (_ for _ in ()).throw(AssertionError("legacy FileOps.clean_file must not be called")),
    )
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    with TestClient(app) as client:
        response = client.post("/admin/api/dedup/files/file-1/clean", json={"action": "trash"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dedup.files.plan_service_unavailable"
