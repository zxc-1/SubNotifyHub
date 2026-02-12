from __future__ import annotations

from notifier.notifiers.telegram import _extract_md_text_links_external_only, _to_tg_entities

from tests.snapshot_utils import assert_snapshot


def test_external_links_line_only_snapshot():
    src = (
        "🎬 标题：Example\n"
        "📎 外链: [Ali](https://example.com/a) [B](https://example.com/b)\n"
        "备注: [do-not-convert](https://should.not.convert)\n"
    )

    plain, ents_char = _extract_md_text_links_external_only(src)
    ents = _to_tg_entities(plain, ents_char)

    assert_snapshot(
        "telegram_external_links",
        {
            "src": src,
            "plain": plain,
            "entities_char": ents_char,
            "entities_tg": ents,
        },
    )
