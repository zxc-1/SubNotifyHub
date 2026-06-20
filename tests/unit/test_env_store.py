from __future__ import annotations

from contextlib import contextmanager

from core.storage import env_store


def test_update_env_file_returns_false_and_rolls_back_on_verify_mismatch(monkeypatch, tmp_path) -> None:
    path = tmp_path / ".env"
    lock_active = {"value": False}
    loads = [
        {"KEEP": "old", "TOKEN": "old"},
        {"KEEP": "old", "TOKEN": "wrong"},
    ]
    dumps: list[tuple[bool, dict[str, str]]] = []

    @contextmanager
    def fake_file_lock(_lock_path):
        lock_active["value"] = True
        try:
            yield
        finally:
            lock_active["value"] = False

    def fake_load_env_file(_path):
        return dict(loads.pop(0))

    def fake_dump_env_file(_path, values):
        dumps.append((lock_active["value"], dict(values)))

    import core.storage.fs as storage_fs

    monkeypatch.setattr(env_store, "env_path", lambda: path)
    monkeypatch.setattr(env_store, "_file_lock", fake_file_lock)
    monkeypatch.setattr(storage_fs, "load_env_file", fake_load_env_file)
    monkeypatch.setattr(storage_fs, "dump_env_file", fake_dump_env_file)

    ok = env_store.update_env_file({"TOKEN": "new"}, verify=True)

    assert ok is False
    assert dumps == [
        (True, {"KEEP": "old", "TOKEN": "new"}),
        (True, {"KEEP": "old", "TOKEN": "old"}),
    ]
