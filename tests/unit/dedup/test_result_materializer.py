from __future__ import annotations

from types import SimpleNamespace

from services.dedup.models.media import DuplicateGroup, MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services.result_materializer import materialize_result_groups


def _group(group_id: str, episode: str, file_id: str) -> DuplicateGroup:
    strm_path = f"/media/Show [tmdbid=71728]/Season 03/Show.{episode}.1080p.mkv.strm"
    file = MediaFile(
        file_id=file_id,
        path=f"https://media.example/play?fileId={file_id}",
        name=f"Show.{episode}.mkv",
        size=100,
        data_source="emby",
        quality_score=50,
        provenance=MediaProvenance(
            data_source="emby",
            strm_path=strm_path,
            playback_identity=f":{file_id}",
            cloud115_file_id=None,
            cloud115_parent_cid=None,
            emby_item_id=file_id,
            ownership="unresolved",
        ),
    )
    return DuplicateGroup(
        group_id=group_id,
        media_title="Show",
        media_id="tmdb:71728",
        media_type="tv",
        file_count=1,
        total_size=100,
        reclaimable_size=0,
        files=[file],
    )


def test_materializer_does_not_merge_different_episodes_with_same_series_tmdb() -> None:
    result = materialize_result_groups(
        [_group("episode-8", "S03E08", "8"), _group("episode-9", "S03E09", "9")],
        [],
    )

    assert len(result) == 2
    assert {group.media_id for group in result} == {"tmdb:71728|S03E08", "tmdb:71728|S03E09"}


def test_materializer_merges_same_episode_and_freezes_catalog_poster() -> None:
    first = _group("episode-8-a", "S03E08", "81")
    second = _group("episode-8-b", "S03E08", "82")
    second.files[0].quality_score = 90
    second.files[0].size = 200
    strm_path = second.files[0].provenance.strm_path

    result = materialize_result_groups(
        [first, second],
        [SimpleNamespace(strm_path=strm_path, poster_path="/media/Show [tmdbid=71728]/poster.jpg")],
    )

    assert len(result) == 1
    assert result[0].media_id == "tmdb:71728|S03E08"
    assert result[0].file_count == 2
    assert result[0].recommended_file_id == "82"
    assert result[0].poster_path == "/media/Show [tmdbid=71728]/poster.jpg"
    assert DuplicateGroup.from_dict(result[0].to_dict()).poster_path == result[0].poster_path
