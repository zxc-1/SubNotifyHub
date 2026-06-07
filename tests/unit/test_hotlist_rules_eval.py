from __future__ import annotations

from douban_hotlist.models import HotlistItem
from douban_hotlist.rules_eval import should_auto_create_item


def test_should_auto_create_item_accepts_fallback_top_n_from_poll_flow() -> None:
    item = HotlistItem(subject_id="100", title="Movie", url="https://movie.douban.com/subject/100/", rank=4)

    assert should_auto_create_item(item, rules={}, fallback_top_n=5) is True
    assert should_auto_create_item(item, rules={}, fallback_top_n=3) is False
