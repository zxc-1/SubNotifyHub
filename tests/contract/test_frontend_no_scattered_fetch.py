from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="ignore")


def _active_spa_source_files() -> list[Path]:
    src_root = ROOT / "frontend" / "src"
    return sorted([*src_root.rglob("*.ts"), *src_root.rglob("*.vue")])


@pytest.mark.contract
def test_no_scattered_fetch_in_active_spa_sources() -> None:
    # Hard rule: active SPA code should use feature API/client wrappers instead of
    # one-off fetch calls. Auth endpoints are intentionally direct because they
    # are outside /admin/api and bootstrap the session itself.
    allowed = {
        Path("frontend/src/api/client.ts"),
        Path("frontend/src/features/auth/api.ts"),
        # The native media event stream reads a text/event-stream body and the handshake status
        # (409 EVENT_CURSOR_EXPIRED / 401 / 503), which neither the JSON client nor EventSource exposes.
        Path("frontend/src/api/media/events.ts"),
    }

    source_files = _active_spa_source_files()
    assert source_files, "No active SPA source files discovered; fetch-gate test is ineffective."

    offenders: list[str] = []
    for js in source_files:
        rel = js.relative_to(ROOT)
        text = _read_text(js)
        if "fetch(" in text and rel not in allowed:
            offenders.append(str(rel))

        # Ban silent JSON swallowing patterns in active SPA code.
        if re.search(r"\.json\s*\(\s*\)\s*\.catch\s*\(", text):
            offenders.append(str(rel) + "  (uses res.json().catch(...))")

    assert not offenders, "Direct fetch() or silent JSON swallowing is forbidden in active SPA sources. Use feature API/client wrappers instead.\n" + "\n".join(
        offenders
    )
