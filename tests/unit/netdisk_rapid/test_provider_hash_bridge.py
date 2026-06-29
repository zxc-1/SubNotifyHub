from services.netdisk_rapid.provider_hash_bridge import ProviderHashBridge


def test_bridge_extracts_123_sha1_and_md5_from_hashinfo_dict():
    item = {
        "provider": "123",
        "hashinfo": {"sha1": "a" * 40, "md5": "b" * 32},
        "file_id": "123-file-1",
    }

    meta = ProviderHashBridge().from_openlist_item(item)

    assert meta.provider == "123"
    assert meta.hashes.sha1 == "A" * 40
    assert meta.hashes.md5 == "b" * 32
    assert meta.file_id == "123-file-1"


def test_bridge_extracts_quark_uc_hash_aliases():
    item = {
        "provider": "quark",
        "hashes": {"sha1_hash": "c" * 40, "md5_hash": "d" * 32},
        "fid": "quark-fid-1",
    }

    meta = ProviderHashBridge().from_openlist_item(item)

    assert meta.provider == "quark"
    assert meta.hashes.sha1 == "C" * 40
    assert meta.hashes.md5 == "d" * 32
    assert meta.file_id == "quark-fid-1"


def test_bridge_keeps_189_md5_without_claiming_sha1():
    item = {"provider": "189", "md5": "e" * 32}

    meta = ProviderHashBridge().from_openlist_item(item)

    assert meta.provider == "189"
    assert meta.hashes.md5 == "e" * 32
    assert meta.hashes.sha1 is None


def test_bridge_extracts_pikpak_sha1_and_gcid():
    item = {"provider": "pikpak", "hash": "f" * 40, "gcid": "ABCDEF123"}

    meta = ProviderHashBridge().from_openlist_item(item)

    assert meta.provider == "pikpak"
    assert meta.hashes.sha1 == "F" * 40
    assert meta.gcid == "ABCDEF123"
    assert meta.hashes.provider_hash["gcid"] == "ABCDEF123"


def test_bridge_decodes_baidu_obfuscated_md5_without_creating_sha1():
    item = {"provider": "baidu", "md5": "012345678gabcdef0123456789abcdef"}

    meta = ProviderHashBridge().from_openlist_item(item)

    assert meta.provider == "baidu"
    assert meta.hashes.md5 is not None
    assert len(meta.hashes.md5) == 32
    assert meta.hashes.sha1 is None
