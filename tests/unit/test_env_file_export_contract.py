from __future__ import annotations

import importlib

import pytest


@pytest.mark.parametrize("module_name", ["core.fs", "core.storage.fs"])
def test_dump_env_file_removes_uppercase_export_assignment(module_name: str, tmp_path) -> None:
    fs = importlib.import_module(module_name)
    env_file = tmp_path / ".env"
    env_file.write_text("EXPORT A=old\nB=keep\n", encoding="utf-8")

    fs.dump_env_file(env_file, {"B": "keep"})

    assert fs.load_env_file(env_file) == {"B": "keep"}
