"""Property-based tests for mask_sensitive function.

**Feature: missing-api-endpoints**
**Property 7: Sensitive Field Masking**
**Validates: Requirements 1.10, 6.1, 6.2, 6.3, 6.4**
"""

from hypothesis import given, strategies as st, settings as hyp_settings
import pytest

from admin.routes_base import mask_sensitive


class TestMaskSensitiveProperties:
    """Property-based tests for mask_sensitive function."""

    @given(st.text(min_size=0, max_size=100))
    @hyp_settings(max_examples=100)
    def test_empty_or_whitespace_returns_empty(self, value: str):
        """Empty or whitespace-only values should return empty string.
        
        **Validates: Requirements 6.3**
        """
        if not value.strip():
            result = mask_sensitive(value)
            assert result == "", f"Expected empty string for whitespace input, got: {result!r}"

    @given(st.text(min_size=1, max_size=8, alphabet=st.characters(blacklist_categories=('Cs',))))
    @hyp_settings(max_examples=100)
    def test_short_values_fully_masked(self, value: str):
        """Values with length <= 8 should be entirely masked as '****'.
        
        **Validates: Requirements 6.2**
        """
        if value.strip():  # Only test non-empty values
            result = mask_sensitive(value)
            assert result == "****", f"Expected '****' for short value {value!r}, got: {result!r}"

    @given(st.text(min_size=9, max_size=100, alphabet=st.characters(blacklist_categories=('Cs',))))
    @hyp_settings(max_examples=100)
    def test_long_values_show_first_and_last_chars(self, value: str):
        """Values with length > 8 should show first 4 and last 4 characters.
        
        **Validates: Requirements 6.1, 6.2**
        """
        stripped = value.strip()
        if stripped and len(stripped) > 8:  # Only test values that are long after stripping
            result = mask_sensitive(value)
            expected_prefix = stripped[:4]
            expected_suffix = stripped[-4:]
            
            assert result.startswith(expected_prefix), \
                f"Expected result to start with {expected_prefix!r}, got: {result!r}"
            assert result.endswith(expected_suffix), \
                f"Expected result to end with {expected_suffix!r}, got: {result!r}"
            assert "****" in result, \
                f"Expected '****' in middle of result, got: {result!r}"

    @given(st.none())
    @hyp_settings(max_examples=10)
    def test_none_returns_empty(self, value):
        """None values should return empty string.
        
        **Validates: Requirements 6.3**
        """
        result = mask_sensitive(value)
        assert result == "", f"Expected empty string for None, got: {result!r}"

    @given(st.text(min_size=9, max_size=100, alphabet=st.characters(blacklist_categories=('Cs',))))
    @hyp_settings(max_examples=100)
    def test_masked_value_shorter_than_original(self, value: str):
        """Masked value should be shorter than or equal to original for long values.
        
        **Validates: Requirements 6.1**
        """
        stripped = value.strip()
        if stripped and len(stripped) > 8:
            result = mask_sensitive(value)
            # Result should be: 4 chars + "****" + 4 chars = 12 chars
            assert len(result) == 12, \
                f"Expected masked length 12 for long value, got: {len(result)}"

    @given(st.text(min_size=1, max_size=100, alphabet=st.characters(blacklist_categories=('Cs',))))
    @hyp_settings(max_examples=100)
    def test_original_value_not_fully_exposed(self, value: str):
        """Original value should never be fully exposed in the result.
        
        **Validates: Requirements 6.4**
        """
        if value.strip() and len(value.strip()) > 8:
            result = mask_sensitive(value)
            stripped = value.strip()
            # The full original value should not appear in the result
            assert stripped not in result, \
                f"Original value should not be fully exposed in result"


class TestMaskSensitiveEdgeCases:
    """Edge case tests for mask_sensitive function."""

    def test_exactly_8_chars(self):
        """Value with exactly 8 characters should be fully masked."""
        result = mask_sensitive("12345678")
        assert result == "****"

    def test_exactly_9_chars(self):
        """Value with exactly 9 characters should show first 4 and last 4."""
        result = mask_sensitive("123456789")
        assert result == "1234****6789"

    def test_typical_api_key(self):
        """Typical API key should be properly masked."""
        api_key = "sk-1234567890abcdefghijklmnop"
        result = mask_sensitive(api_key)
        assert result == "sk-1****mnop"

    def test_typical_token(self):
        """Typical token should be properly masked."""
        token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0"
        result = mask_sensitive(token)
        assert result.startswith("eyJh")
        assert result.endswith("In0")
        assert "****" in result

    def test_whitespace_only(self):
        """Whitespace-only string should return empty."""
        result = mask_sensitive("   ")
        assert result == ""

    def test_leading_trailing_whitespace(self):
        """Leading/trailing whitespace should be stripped before masking."""
        result = mask_sensitive("  123456789  ")
        assert result == "1234****6789"
