from application.usecases.share_resolver.search_cache import LRUSearchCache


def test_search_cache_isolates_cached_results_from_caller_mutation():
    cache = LRUSearchCache(max_size=10, ttl_sec=3600.0)
    results = [{"id": 1, "title": "Dune"}]

    cache.set("Dune", 2021, "movie", results)
    results[0]["title"] = "mutated-before-read"

    cached = cache.get("Dune", 2021, "movie")
    assert cached == [{"id": 1, "title": "Dune"}]

    cached[0]["title"] = "mutated-after-read"
    cached.append({"id": 2, "title": "Noise"})

    assert cache.get("Dune", 2021, "movie") == [{"id": 1, "title": "Dune"}]
