def test_messages_keep_titles_links_and_unrelated_ids_for_cursor():
    from integrations.media_workflows.tg_message_parser import parse_tg_messages

    rows = parse_tg_messages(
        '<div class="tgme_widget_message" data-post="sample/16">'
        '<div class="tgme_widget_message_text">Title A<br><a href="https://115.com/s/first">网盘</a> 提取码: abcd<br>'
        'Title B<br><a href="magnet:?xt=urn:btih:0000000000000000000000000000000000000000">magnet</a></div>'
        '<time datetime="2026-01-01T12:34:00+00:00"></time></div>'
        '<div class="tgme_widget_message" data-post="sample/7"><div class="tgme_widget_message_text">无链接</div></div>',
        "sample",
    )
    assert [row["message_id"] for row in rows] == [16, 7]
    assert [(link["title"], link["password"]) for link in rows[0]["resources"]] == [("Title A", "abcd"), ("Title B", None)]
    assert rows[0]["published_at_ms"] == 1_767_270_840_000
    assert rows[1]["resources"] == []
