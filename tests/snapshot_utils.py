from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SNAP_DIR = Path(__file__).resolve().parent / "snapshots"


def assert_snapshot(name: str, obj: Any) -> None:
    """Tiny snapshot helper without extra dependencies.

    Snapshot files live in tests/snapshots/<name>.json.
    """

    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    path = SNAP_DIR / f"{name}.json"
    got = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if not path.exists():
        if os.getenv("UPDATE_SNAPSHOTS", "").lower() in {"1", "true", "yes", "on"}:
            path.write_text(got, encoding="utf-8")
            return
        raise AssertionError(f"snapshot missing: {path}. Set UPDATE_SNAPSHOTS=1 to create it intentionally.")
    exp = path.read_text(encoding="utf-8")
    assert exp == got
