from services.dedup.services.scanner_sources import parse_115_item


def test_parse_115_item_preserves_authenticated_parent_cid() -> None:
    file = parse_115_item(
        object(),
        {
            "fid": "42001",
            "n": "Movie.2026.1080p.mkv",
            "pc": "pickcode42",
            "s": 1024,
        },
        parent_cid=991,
    )

    assert file.file_id == "42001"
    assert file.pick_code == "pickcode42"
    assert file.parent_id == 991
