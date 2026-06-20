from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from core.storage.file_lock import file_lock


def test_file_lock_degrades_to_noop_when_parent_mkdir_fails() -> None:
    with patch.object(Path, "mkdir", side_effect=OSError("mkdir denied")):
        entered = False
        try:
            with file_lock(Path("/tmp/demo.lock")):
                entered = True
        except OSError as exc:  # pragma: no cover - current RED path
            raise AssertionError("file_lock should degrade to no-op when parent mkdir fails") from exc

    assert entered is True
