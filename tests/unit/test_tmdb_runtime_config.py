from integrations.tmdb_match import runtime_config


def test_configure_tmdb_match_runtime_ignores_short_retry_backoff_tuple() -> None:
    original = runtime_config.get_tmdb_match_runtime()
    try:
        runtime_config.configure_tmdb_match_runtime(retry_backoff=(2.5, 3.5))
        baseline = runtime_config.get_tmdb_match_runtime().retry_backoff

        runtime_config.configure_tmdb_match_runtime(retry_backoff=(9.0,))

        assert runtime_config.get_tmdb_match_runtime().retry_backoff == baseline
    finally:
        runtime_config.configure_tmdb_match_runtime(
            build_api_url=original.build_api_url,
            timeout_s=original.timeout_s,
            retry_max_attempts=original.retry_max_attempts,
            retry_backoff=original.retry_backoff,
        )


def test_configure_tmdb_match_runtime_clamps_non_positive_timeout_and_attempts() -> None:
    original = runtime_config.get_tmdb_match_runtime()
    try:
        runtime_config.configure_tmdb_match_runtime(timeout_s=-1, retry_max_attempts=0)

        config = runtime_config.get_tmdb_match_runtime()

        assert config.timeout_s > 0
        assert config.retry_max_attempts >= 1
    finally:
        runtime_config.configure_tmdb_match_runtime(
            build_api_url=original.build_api_url,
            timeout_s=original.timeout_s,
            retry_max_attempts=original.retry_max_attempts,
            retry_backoff=original.retry_backoff,
        )
