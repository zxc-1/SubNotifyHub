from __future__ import annotations

from application.usecases.share_resolver.title_alias import _get_cached_aliases, _set_cached_aliases, clear_alias_cache


def test_alias_cache_keeps_snapshot_isolated_from_caller_mutation() -> None:
    clear_alias_cache()

    aliases = ["Dune"]
    _set_cached_aliases(1001, "movie", aliases)

    aliases.append("Polluted")
    cached = _get_cached_aliases(1001, "movie")

    assert cached is not None
    assert cached.aliases == ["Dune"]

    cached.aliases.append("External mutation")
    cached_again = _get_cached_aliases(1001, "movie")

    assert cached_again is not None
    assert cached_again.aliases == ["Dune"]

    clear_alias_cache()
