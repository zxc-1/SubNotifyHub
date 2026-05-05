"""Contract: human-readable-logs - startup hook names must be human-readable.

Rationale: We removed the heuristic humanize converter. Startup hooks must provide
explicit Chinese titles at the source, while keeping stable tags in `hook=` kv.
"""

from __future__ import annotations

import re

from bootstrap.lifecycle_hooks import shutdown_hooks, startup_hooks

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def test_startup_hooks_have_titles() -> None:
    hooks = startup_hooks()
    assert hooks, "startup_hooks() should not be empty"
    missing = []
    for hk in hooks:
        title = getattr(hk, "title", None)
        if not title or not _CJK_RE.search(str(title)):
            missing.append(hk.name)
    assert not missing, f"startup hooks missing Chinese title: {missing}"


def test_lifecycle_hooks_include_dedup_scheduler() -> None:
    startup_names = {hk.name for hk in startup_hooks()}
    shutdown_names = {hk.name for hk in shutdown_hooks()}

    assert "dedup_scheduler: start" in startup_names
    assert "dedup_scheduler: stop" in shutdown_names
