from services.dedup.models import WhitelistData, WhitelistItem


def test_directory_whitelist_requires_path_boundary() -> None:
    data = WhitelistData(
        items=[
            WhitelistItem(
                item_id="dir-1",
                item_type="directory",
                path="/media/protected",
                reason="legacy",
                added_at="2024-01-01T00:00:00",
                added_by="user",
            )
        ]
    )

    assert data.is_protected("/media/protected/movie.mkv")
    assert not data.is_protected("/media/protectedx/movie.mkv")
