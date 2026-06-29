from services.netdisk_rapid.openlist_adapter import OpenListAdapter


class EmptyOpenListApi:
    pass


def test_source_object_uses_provider_hash_bridge_metadata():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=EmptyOpenListApi())
    item = {
        "provider": "quark",
        "name": "a.mkv",
        "size": 6,
        "is_dir": False,
        "path": "/movies/a.mkv",
        "raw_url": "https://example.invalid/a.mkv",
        "hashes": {"sha1_hash": "c" * 40, "md5_hash": "d" * 32, "fid": "hash-fid-1"},
        "fid": "quark-fid-1",
    }

    source = adapter.source_object_from_item("/movies/a.mkv", item)

    assert source.provider == "quark"
    assert source.identity.startswith("openlist:path:")
    assert source.hashes.sha1 == "C" * 40
    assert source.hashes.md5 == "d" * 32
    assert source.hashes.provider_hash["fid"] == "hash-fid-1"


def test_source_object_keeps_provider_native_identifiers_for_later_readers():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=EmptyOpenListApi())
    item = {
        "provider": "115_share",
        "name": "a.mkv",
        "size": 6,
        "is_dir": False,
        "path": "/movies/a.mkv",
        "sha1": "a" * 40,
        "file_id": "fid-1",
        "pickcode": "pick-1",
        "share_code": "swn123",
        "receive_code": "abcd",
        "snap_id": "snap-1",
        "cid": "cid-1",
    }

    source = adapter.source_object_from_item("/movies/a.mkv", item)

    assert source.provider_metadata.file_id == "fid-1"
    assert source.provider_metadata.pickcode == "pick-1"
    assert source.provider_metadata.raw["share_code"] == "swn123"
    assert source.provider_metadata.raw["cid"] == "cid-1"


def test_source_object_preserves_openlist_hashinfo_fallback_behavior():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=EmptyOpenListApi())
    item = {
        "name": "a.mkv",
        "size": 6,
        "is_dir": False,
        "hashinfo": {True: "dirty", "etag": True},
        "hash_info": "sha1:" + "a" * 40,
    }

    source = adapter.source_object_from_item("/movies/a.mkv", item)

    assert source.provider == "openlist"
    assert source.hashes.sha1 == "A" * 40
    assert source.hashes.provider_hash == {}
