from __future__ import annotations


def test_crawler_state_contract_exports() -> None:
    """Guard against refactors that break crawler startup.

    The crawler pipeline imports these symbols at module import time.
    If they disappear, the crawler service fails to start and admin pages
    will report "crawler DB pool not ready".
    """

    from crawler.db import state as st

    assert hasattr(st, "get_source_cursor")
    assert hasattr(st, "merge_source_cursor")
    assert hasattr(st, "update_source_cursor_max_int")
