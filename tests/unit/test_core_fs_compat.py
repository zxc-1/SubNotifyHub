from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest


def test_core_fs_dump_env_file_reraises_write_failure() -> None:
    from core.fs import dump_env_file

    with patch("pathlib.Path.write_text", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            dump_env_file(Path("/tmp/test.env"), {"A": "1"})


def test_core_fs_load_env_file_returns_empty_on_read_failure(tmp_path) -> None:
    from core.fs import load_env_file

    env_file = tmp_path / ".env"
    env_file.write_text("A=1\n", encoding="utf-8")

    with patch("pathlib.Path.read_text", side_effect=OSError("unreadable")):
        assert load_env_file(env_file) == {}
