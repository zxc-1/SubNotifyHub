from integrations.tmdb_match import cache as tmdb_cache


def test_alias_cache_get_returns_snapshot_not_mutable_shared_reference() -> None:
    key = ("movie", 1001, "en-US")
    tmdb_cache._ALIAS_CACHE.clear()

    source = ["Dune"]
    tmdb_cache.alias_cache_put(key, source)
    source.append("Polluted")

    cached = tmdb_cache.alias_cache_get(key)
    assert cached == ["Dune"]

    assert cached is not None
    cached.append("External mutation")

    cached_again = tmdb_cache.alias_cache_get(key)
    assert cached_again == ["Dune"]
