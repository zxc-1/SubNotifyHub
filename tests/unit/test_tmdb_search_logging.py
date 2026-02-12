from __future__ import annotations



def test_tmdb_search_does_not_spam_info_fetch_logs() -> None:
    """Regression test:

    We previously logged every TMDB search page via INFO lines, which caused business logs to be flooded.

    Human-readable logs spec: per-page request logs should be detail-only, gated by BIZ_DETAIL.
    """
    with open("integrations/tmdb_match/search.py", "r", encoding="utf-8") as f:
        src = f.read()

    # Should not call legacy log_fetch helper
    assert "log_fetch" not in src

    # Should have per-page request logs in detail mode only
    assert "· 详细：发送搜索请求" in src
    assert "biz.detail(" in src

    # Should not use detail_item batching for per-page logs (keeps output format consistent with specs)
    assert "detail_item" not in src
