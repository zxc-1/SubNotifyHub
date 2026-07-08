from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _scripts() -> dict[str, str]:
    package = json.loads((PROJECT_ROOT / "package.json").read_text(encoding="utf-8"))
    return package["scripts"]


def test_local_start_scripts_export_strm_root_for_dev_resolver() -> None:
    scripts = _scripts()

    for script_name in ("start", "start:dev"):
        script = scripts[script_name]
        assert "DEDUP_STRM_ROOTS=${DEDUP_STRM_ROOTS:-${MEDIA_DIR:-$HOME/Desktop/emby-orbstack/strm}}" in script
        assert script.index("DEDUP_STRM_ROOTS=") < script.index("uvicorn app:app")
