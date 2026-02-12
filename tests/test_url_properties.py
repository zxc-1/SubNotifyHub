"""Property-based tests for URL constants module.

Feature: url-constants-centralization
Tests the correctness properties of URL builder functions.
"""

from __future__ import annotations

import urllib.parse

import pytest
from hypothesis import given, settings as hyp_settings, strategies as st

from settings.urls import (
    URLCategory,
    get_url,
    get_telegram_api_url,
    get_tmdb_api_url,
    get_tmdb_image_url,
    get_tmdb_detail_url,
    get_imdb_url,
    get_douban_search_url,
    get_115_share_url,
)


# Strategies for generating test data
# Avoid control characters and null bytes that could cause issues
safe_text = st.text(
    alphabet=st.characters(
        blacklist_categories=("Cs", "Cc"),  # No surrogates or control chars
        blacklist_characters="\x00\r\n",
    ),
    min_size=1,
    max_size=100,
)

# Token-like strings (alphanumeric with some special chars)
token_text = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:_-",
    min_size=1,
    max_size=50,
)

# Method names (alphanumeric)
method_text = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_",
    min_size=1,
    max_size=30,
)

# Path-like strings
path_text = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/_-.",
    min_size=1,
    max_size=100,
)

# Image size options
image_sizes = st.sampled_from(["w92", "w154", "w185", "w342", "w500", "w780", "original"])

# Media types
media_types = st.sampled_from(["movie", "tv", "episode", "season", "series"])

# TMDB IDs
tmdb_ids = st.integers(min_value=1, max_value=10000000)

# IMDB IDs
imdb_ids = st.from_regex(r"tt[0-9]{7,10}", fullmatch=True)

# Share codes
share_codes = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
    min_size=4,
    max_size=20,
)

# Passwords (optional)
passwords = st.one_of(
    st.none(),
    st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
        min_size=1,
        max_size=10,
    ),
)


class TestURLCategoryDefaults:
    """Test that all URL categories have valid defaults."""

    def test_all_categories_have_defaults(self):
        """All URL categories should have a default URL defined."""
        for category in URLCategory:
            url = get_url(category)
            assert url, f"Category {category} should have a default URL"
            assert url.startswith("http"), f"Category {category} URL should start with http"


class TestTelegramAPIURL:
    """Property 1: Telegram API URL 格式正确性
    
    Feature: url-constants-centralization, Property 1: Telegram API URL format
    Validates: Requirements 3.1
    """

    @given(token=token_text, method=method_text)
    @hyp_settings(max_examples=100)
    def test_telegram_url_contains_token_and_method(self, token: str, method: str):
        """For any token and method, the URL should contain both."""
        url = get_telegram_api_url(token, method)
        
        # Should start with Telegram API base
        base = get_url(URLCategory.TELEGRAM_API)
        assert url.startswith(base), f"URL should start with {base}"
        
        # Should contain /bot{token}/
        assert f"/bot{token}/" in url, "URL should contain /bot{token}/"
        
        # Should end with method
        assert url.endswith(method), f"URL should end with {method}"

    def test_telegram_url_example(self):
        """Specific example test."""
        url = get_telegram_api_url("123:ABC", "sendMessage")
        assert url == "https://api.telegram.org/bot123:ABC/sendMessage"


class TestTMDBAPIURL:
    """Property 2: TMDB API URL 格式正确性
    
    Feature: url-constants-centralization, Property 2: TMDB API URL format
    Validates: Requirements 3.2
    """

    @given(path=path_text)
    @hyp_settings(max_examples=100)
    def test_tmdb_api_url_contains_path(self, path: str):
        """For any path, the URL should contain it."""
        url = get_tmdb_api_url(path)
        
        # Should start with TMDB API base
        base = get_url(URLCategory.TMDB_API)
        assert url.startswith(base), f"URL should start with {base}"
        
        # Should contain the path (normalized with leading /)
        normalized_path = path if path.startswith("/") else "/" + path
        assert normalized_path in url, f"URL should contain {normalized_path}"

    def test_tmdb_api_url_example(self):
        """Specific example test."""
        url = get_tmdb_api_url("/movie/123")
        assert url == "https://api.themoviedb.org/3/movie/123"

    def test_tmdb_api_url_without_leading_slash(self):
        """Path without leading slash should be normalized."""
        url = get_tmdb_api_url("movie/123")
        assert url == "https://api.themoviedb.org/3/movie/123"


class TestTMDBImageURL:
    """Property 3: TMDB Image URL 格式正确性
    
    Feature: url-constants-centralization, Property 3: TMDB Image URL format
    Validates: Requirements 3.3
    """

    @given(path=path_text, size=image_sizes)
    @hyp_settings(max_examples=100)
    def test_tmdb_image_url_contains_size_and_path(self, path: str, size: str):
        """For any path and size, the URL should contain both."""
        url = get_tmdb_image_url(path, size)
        
        # Should start with TMDB image base
        base = get_url(URLCategory.TMDB_IMAGE)
        assert url.startswith(base), f"URL should start with {base}"
        
        # Should contain the size
        assert f"/{size}" in url, f"URL should contain /{size}"
        
        # Should contain the path
        normalized_path = path if path.startswith("/") else "/" + path
        assert url.endswith(normalized_path), f"URL should end with {normalized_path}"

    def test_tmdb_image_url_example(self):
        """Specific example test."""
        url = get_tmdb_image_url("/abc123.jpg")
        assert url == "https://image.tmdb.org/t/p/w500/abc123.jpg"

    def test_tmdb_image_url_with_size(self):
        """Test with explicit size."""
        url = get_tmdb_image_url("/abc123.jpg", "original")
        assert url == "https://image.tmdb.org/t/p/original/abc123.jpg"


class TestTMDBDetailURL:
    """Property 4: TMDB Detail URL 格式正确性
    
    Feature: url-constants-centralization, Property 4: TMDB Detail URL format
    Validates: Requirements 3.4
    """

    @given(media_type=media_types, tmdb_id=tmdb_ids)
    @hyp_settings(max_examples=100)
    def test_tmdb_detail_url_format(self, media_type: str, tmdb_id: int):
        """For any media_type and tmdb_id, the URL should be correctly formatted."""
        url = get_tmdb_detail_url(media_type, tmdb_id)
        
        # Should start with TMDB web base
        base = get_url(URLCategory.TMDB_WEB)
        assert url.startswith(base), f"URL should start with {base}"
        
        # Should contain the tmdb_id
        assert str(tmdb_id) in url, f"URL should contain {tmdb_id}"
        
        # Should have correct media type path
        if media_type in ("episode", "season", "series", "tv"):
            assert "/tv/" in url, "TV-like types should use /tv/ path"
        else:
            assert "/movie/" in url, "Movie type should use /movie/ path"

    def test_tmdb_detail_url_movie_example(self):
        """Specific movie example test."""
        url = get_tmdb_detail_url("movie", 123)
        assert url == "https://www.themoviedb.org/movie/123"

    def test_tmdb_detail_url_tv_example(self):
        """Specific TV example test."""
        url = get_tmdb_detail_url("tv", 456)
        assert url == "https://www.themoviedb.org/tv/456"

    def test_tmdb_detail_url_episode_maps_to_tv(self):
        """Episode type should map to TV."""
        url = get_tmdb_detail_url("episode", 789)
        assert url == "https://www.themoviedb.org/tv/789"


class TestIMDBURL:
    """Property 5: IMDB URL 格式正确性
    
    Feature: url-constants-centralization, Property 5: IMDB URL format
    Validates: Requirements 3.5
    """

    @given(imdb_id=imdb_ids)
    @hyp_settings(max_examples=100)
    def test_imdb_url_contains_id(self, imdb_id: str):
        """For any imdb_id, the URL should contain it."""
        url = get_imdb_url(imdb_id)
        
        # Should start with IMDB base
        base = get_url(URLCategory.IMDB_TITLE)
        assert url.startswith(base), f"URL should start with {base}"
        
        # Should contain the imdb_id
        assert imdb_id in url, f"URL should contain {imdb_id}"

    def test_imdb_url_example(self):
        """Specific example test."""
        url = get_imdb_url("tt1234567")
        assert url == "https://www.imdb.com/title/tt1234567"


class TestDoubanSearchURL:
    """Property 6: Douban Search URL 格式正确性
    
    Feature: url-constants-centralization, Property 6: Douban Search URL format
    Validates: Requirements 3.6
    """

    @given(query=safe_text)
    @hyp_settings(max_examples=100)
    def test_douban_search_url_contains_encoded_query(self, query: str):
        """For any query, the URL should contain URL-encoded query."""
        url = get_douban_search_url(query)
        
        # Should start with Douban search base
        base = get_url(URLCategory.DOUBAN_SEARCH)
        assert url.startswith(base), f"URL should start with {base}"
        
        # Should contain ?q= parameter
        assert "?q=" in url, "URL should contain ?q= parameter"
        
        # The encoded query should be in the URL
        encoded = urllib.parse.quote(query)
        assert encoded in url, f"URL should contain encoded query {encoded}"

    def test_douban_search_url_example(self):
        """Specific example test."""
        url = get_douban_search_url("流浪地球")
        assert url.startswith("https://www.douban.com/search?q=")
        assert "%E6%B5%81%E6%B5%AA%E5%9C%B0%E7%90%83" in url

    def test_douban_search_url_with_year(self):
        """Test with year parameter."""
        url = get_douban_search_url("流浪地球", 2019)
        assert "2019" in url


class TestCloud115ShareURL:
    """Property 7: 115 Share URL 格式正确性
    
    Feature: url-constants-centralization, Property 7: 115 Share URL format
    Validates: Requirements 3.7
    """

    @given(share_code=share_codes, password=passwords)
    @hyp_settings(max_examples=100)
    def test_115_share_url_format(self, share_code: str, password: str | None):
        """For any share_code and password, the URL should be correctly formatted."""
        url = get_115_share_url(share_code, password)
        
        # Should start with 115 share base
        base = get_url(URLCategory.CLOUD115_SHARE)
        assert url.startswith(base), f"URL should start with {base}"
        
        # Should contain the share_code
        assert share_code in url, f"URL should contain {share_code}"
        
        # If password is provided, should contain password parameter
        if password:
            assert f"?password={password}" in url, "URL should contain password parameter"
        else:
            assert "?password=" not in url, "URL should not contain password parameter"

    def test_115_share_url_without_password(self):
        """Specific example without password."""
        url = get_115_share_url("abc123")
        assert url == "https://115.com/s/abc123"

    def test_115_share_url_with_password(self):
        """Specific example with password."""
        url = get_115_share_url("abc123", "pwd")
        assert url == "https://115.com/s/abc123?password=pwd"
