from __future__ import annotations

from pathlib import Path
from unittest.mock import patch


def test_update_env_file_returns_false_when_verify_raises_configuration_error() -> None:
    from core.exceptions.base import ConfigurationError
    from core.storage.env_store import update_env_file

    with (
        patch("core.storage.env_store.env_path", return_value=Path("/tmp/test.env")),
        patch("core.storage.env_store._file_lock"),
        patch("core.storage.fs.dump_env_file") as dump_env,
        patch(
            "core.storage.fs.load_env_file",
            side_effect=[{}, {"A": "mismatch"}],
        ),
    ):
        try:
            result = update_env_file({"A": "1"}, verify=True)
        except ConfigurationError as exc:
            raise AssertionError("ConfigurationError leaked instead of returning False") from exc

    assert result is False
    assert dump_env.call_count >= 2  # write new content + rollback old snapshot


def test_update_env_file_returns_false_when_write_fails_without_verify(tmp_path) -> None:
    from core.storage.env_store import update_env_file

    env_file = tmp_path / ".env"

    with (
        patch("core.storage.env_store.env_path", return_value=env_file),
        patch("core.storage.env_store._file_lock"),
        patch("pathlib.Path.write_text", side_effect=OSError("disk full")),
    ):
        result = update_env_file({"A": "1"}, verify=False)

    assert result is False
