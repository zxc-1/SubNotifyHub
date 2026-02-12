"""Property tests for configuration default value preservation.

**Feature: hardcoded-config-unification, Property 6: 默认值保持**
**Validates: Requirements 5.5, 8.1**

For any configuration category, the default value should match the original
hardcoded value in the codebase, ensuring backward compatibility.
"""
from __future__ import annotations

import pytest

from settings.timeouts import (
    TimeoutCategory,
    _TIMEOUT_DEFAULTS,
)
from settings.retries import (
    RetryCategory,
    _RETRY_DEFAULTS,
)
from settings.caches import (
    CacheTTL,
    CacheSize,
    _TTL_DEFAULTS,
    _SIZE_DEFAULTS,
)
from settings.database import (
    DBConfig,
    _DB_DEFAULTS,
)


# === Original Hardcoded Values ===
# These values are extracted from the original codebase to verify
# that the new configuration modules preserve backward compatibility.

# Original timeout values (seconds)
ORIGINAL_TIMEOUT_VALUES = {
    TimeoutCategory.HTTP_DEFAULT: 10.0,   # core/http_clients.py: timeout=10.0
    TimeoutCategory.HTTP_SHORT: 5.0,      # various short timeout usages
    TimeoutCategory.HTTP_LONG: 30.0,      # core/persist_cache.py: timeout=30
    TimeoutCategory.DB_CONNECT: 30.0,     # tg_bot/storage/db.py: timeout=30
    TimeoutCategory.DB_BUSY: 5.0,         # tg_bot/storage/db.py: busy_timeout=5000 (5 seconds)
    TimeoutCategory.TASK_DEFAULT: 30.0,   # default task timeout
    TimeoutCategory.TASK_LONG: 120.0,     # long task timeout
    TimeoutCategory.TASK_SHORT: 10.0,     # short task timeout
    TimeoutCategory.TG_API: 12.0,         # tg_bot/infra/telegram_api.py: timeout=12.0
    TimeoutCategory.TMDB_API: 8.0,        # integrations/tmdb_match: timeout=8.0
    TimeoutCategory.CLOUD115_API: 15.0,   # integrations/cloud115/qrcode.py: timeout=15.0
    TimeoutCategory.MH_API: 15.0,         # forward_bridge/mh_api.py: timeout=15
}

# Original retry values
ORIGINAL_RETRY_VALUES = {
    RetryCategory.HTTP_DEFAULT: {"max_retries": 3, "backoff_base": 1.0, "backoff_max": 30.0},
    RetryCategory.HTTP_CRITICAL: {"max_retries": 5, "backoff_base": 1.0, "backoff_max": 60.0},
    RetryCategory.DB_DEFAULT: {"max_retries": 3, "backoff_base": 0.1, "backoff_max": 5.0},
    RetryCategory.TG_API: {"max_retries": 3, "backoff_base": 0.6, "backoff_max": 10.0},
    RetryCategory.EXTERNAL_SERVICE: {"max_retries": 3, "backoff_base": 1.0, "backoff_max": 30.0},
}

# Original cache TTL values (seconds)
ORIGINAL_TTL_VALUES = {
    CacheTTL.SHORT: 60,         # 1 minute
    CacheTTL.MEDIUM: 600,       # 10 minutes
    CacheTTL.LONG: 3600,        # 1 hour
    CacheTTL.PERSISTENT: 86400, # 1 day
}

# Original cache size values
ORIGINAL_SIZE_VALUES = {
    CacheSize.SMALL: 200,
    CacheSize.MEDIUM: 1000,
    CacheSize.LARGE: 5000,
}

# Original database config values
ORIGINAL_DB_VALUES = {
    DBConfig.CONNECT_TIMEOUT: 30,      # tg_bot/storage/db.py: timeout=30
    DBConfig.BUSY_TIMEOUT: 5000,       # tg_bot/storage/db.py: busy_timeout=5000
    DBConfig.RETRY_COUNT: 3,           # various retry counts
    DBConfig.WAL_MODE: True,           # default WAL mode
    DBConfig.CHECK_SAME_THREAD: False, # SQLite default
}


# === Unit Tests ===

class TestTimeoutDefaultsPreservation:
    """Tests for timeout default value preservation.
    
    Property 6: 默认值保持
    Validates: Requirements 5.5, 8.1
    """

    @pytest.mark.parametrize("category", list(TimeoutCategory))
    def test_timeout_default_matches_original(self, category):
        """Each timeout default should match the original hardcoded value."""
        expected = ORIGINAL_TIMEOUT_VALUES[category]
        actual = _TIMEOUT_DEFAULTS[category]
        
        assert actual == expected, \
            f"Timeout default for {category} should be {expected}, got {actual}"

    def test_all_timeout_categories_have_defaults(self):
        """All timeout categories should have default values."""
        for category in TimeoutCategory:
            assert category in _TIMEOUT_DEFAULTS, \
                f"Missing default for {category}"
            assert category in ORIGINAL_TIMEOUT_VALUES, \
                f"Missing original value for {category}"


class TestRetryDefaultsPreservation:
    """Tests for retry default value preservation.
    
    Property 6: 默认值保持
    Validates: Requirements 5.5, 8.1
    """

    @pytest.mark.parametrize("category", list(RetryCategory))
    def test_retry_default_matches_original(self, category):
        """Each retry default should match the original hardcoded value."""
        expected = ORIGINAL_RETRY_VALUES[category]
        actual = _RETRY_DEFAULTS[category]
        
        assert actual.max_retries == expected["max_retries"], \
            f"max_retries for {category} should be {expected['max_retries']}, got {actual.max_retries}"
        assert actual.backoff_base == expected["backoff_base"], \
            f"backoff_base for {category} should be {expected['backoff_base']}, got {actual.backoff_base}"
        assert actual.backoff_max == expected["backoff_max"], \
            f"backoff_max for {category} should be {expected['backoff_max']}, got {actual.backoff_max}"

    def test_all_retry_categories_have_defaults(self):
        """All retry categories should have default values."""
        for category in RetryCategory:
            assert category in _RETRY_DEFAULTS, \
                f"Missing default for {category}"
            assert category in ORIGINAL_RETRY_VALUES, \
                f"Missing original value for {category}"


class TestCacheTTLDefaultsPreservation:
    """Tests for cache TTL default value preservation.
    
    Property 6: 默认值保持
    Validates: Requirements 5.5, 8.1
    """

    @pytest.mark.parametrize("category", list(CacheTTL))
    def test_ttl_default_matches_original(self, category):
        """Each TTL default should match the original hardcoded value."""
        expected = ORIGINAL_TTL_VALUES[category]
        actual = _TTL_DEFAULTS[category]
        
        assert actual == expected, \
            f"TTL default for {category} should be {expected}, got {actual}"

    def test_all_ttl_categories_have_defaults(self):
        """All TTL categories should have default values."""
        for category in CacheTTL:
            assert category in _TTL_DEFAULTS, \
                f"Missing default for {category}"
            assert category in ORIGINAL_TTL_VALUES, \
                f"Missing original value for {category}"


class TestCacheSizeDefaultsPreservation:
    """Tests for cache size default value preservation.
    
    Property 6: 默认值保持
    Validates: Requirements 5.5, 8.1
    """

    @pytest.mark.parametrize("category", list(CacheSize))
    def test_size_default_matches_original(self, category):
        """Each size default should match the original hardcoded value."""
        expected = ORIGINAL_SIZE_VALUES[category]
        actual = _SIZE_DEFAULTS[category]
        
        assert actual == expected, \
            f"Size default for {category} should be {expected}, got {actual}"

    def test_all_size_categories_have_defaults(self):
        """All size categories should have default values."""
        for category in CacheSize:
            assert category in _SIZE_DEFAULTS, \
                f"Missing default for {category}"
            assert category in ORIGINAL_SIZE_VALUES, \
                f"Missing original value for {category}"


class TestDatabaseDefaultsPreservation:
    """Tests for database config default value preservation.
    
    Property 6: 默认值保持
    Validates: Requirements 5.5, 8.1
    """

    @pytest.mark.parametrize("key", list(DBConfig))
    def test_db_default_matches_original(self, key):
        """Each DB config default should match the original hardcoded value."""
        expected = ORIGINAL_DB_VALUES[key]
        actual = _DB_DEFAULTS[key]
        
        assert actual == expected, \
            f"DB config default for {key} should be {expected}, got {actual}"

    def test_all_db_keys_have_defaults(self):
        """All DB config keys should have default values."""
        for key in DBConfig:
            assert key in _DB_DEFAULTS, \
                f"Missing default for {key}"
            assert key in ORIGINAL_DB_VALUES, \
                f"Missing original value for {key}"


class TestBackwardCompatibility:
    """Tests for overall backward compatibility.
    
    Property 6: 默认值保持
    Validates: Requirements 8.1
    """

    def test_timeout_count_matches(self):
        """Number of timeout categories should match original count."""
        assert len(_TIMEOUT_DEFAULTS) == len(ORIGINAL_TIMEOUT_VALUES)
        assert len(_TIMEOUT_DEFAULTS) == len(TimeoutCategory)

    def test_retry_count_matches(self):
        """Number of retry categories should match original count."""
        assert len(_RETRY_DEFAULTS) == len(ORIGINAL_RETRY_VALUES)
        assert len(_RETRY_DEFAULTS) == len(RetryCategory)

    def test_cache_ttl_count_matches(self):
        """Number of TTL categories should match original count."""
        assert len(_TTL_DEFAULTS) == len(ORIGINAL_TTL_VALUES)
        assert len(_TTL_DEFAULTS) == len(CacheTTL)

    def test_cache_size_count_matches(self):
        """Number of size categories should match original count."""
        assert len(_SIZE_DEFAULTS) == len(ORIGINAL_SIZE_VALUES)
        assert len(_SIZE_DEFAULTS) == len(CacheSize)

    def test_db_config_count_matches(self):
        """Number of DB config keys should match original count."""
        assert len(_DB_DEFAULTS) == len(ORIGINAL_DB_VALUES)
        assert len(_DB_DEFAULTS) == len(DBConfig)

    def test_db_busy_timeout_is_milliseconds(self):
        """DB busy timeout should be in milliseconds (5000 = 5 seconds)."""
        assert _DB_DEFAULTS[DBConfig.BUSY_TIMEOUT] == 5000
        # Verify it's consistent with timeout module (which uses seconds)
        from settings.timeouts import get_db_busy_timeout_ms
        import os
        
        # Clear any env override
        env_key = "TIMEOUT_DB_BUSY"
        old_val = os.environ.pop(env_key, None)
        try:
            ms = get_db_busy_timeout_ms()
            assert ms == 5000, f"get_db_busy_timeout_ms() should return 5000, got {ms}"
        finally:
            if old_val is not None:
                os.environ[env_key] = old_val
