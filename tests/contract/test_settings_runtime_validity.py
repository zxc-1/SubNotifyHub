"""Contract test: get_settings() returns valid Settings instance.

**Validates: Requirement 6.2**
THE System SHALL verify that `get_settings()` returns a valid Settings instance.

Feature: config-cleanup, Requirement 6.2
"""
from __future__ import annotations

import pytest


def test_get_settings_returns_valid_instance():
    """Verify get_settings() returns a valid Settings instance with expected fields.
    
    Feature: config-cleanup
    Validates: Requirement 6.2
    """
    from settings.runtime import get_settings
    
    s = get_settings()
    
    # Verify it's a SettingsProxy wrapping a Settings instance
    assert s is not None, "get_settings() should not return None"
    
    # Verify APP_NAME field exists and has expected default value
    assert hasattr(s, "APP_NAME"), "Settings should have APP_NAME field"
    assert s.APP_NAME == "SubNotifyHub", f"Expected APP_NAME='SubNotifyHub', got '{s.APP_NAME}'"
    
    # Verify APP_VERSION field exists
    assert hasattr(s, "APP_VERSION"), "Settings should have APP_VERSION field"
    assert isinstance(s.APP_VERSION, str), "APP_VERSION should be a string"
    
    # Verify other core fields exist
    assert hasattr(s, "LOG_LEVEL"), "Settings should have LOG_LEVEL field"
    assert hasattr(s, "KV_STORE_BACKEND"), "Settings should have KV_STORE_BACKEND field"


def test_get_settings_returns_same_singleton():
    """Verify get_settings() returns the same singleton instance on repeated calls.
    
    Feature: config-cleanup
    Validates: Requirement 6.2
    """
    from settings.runtime import get_settings
    
    s1 = get_settings()
    s2 = get_settings()
    
    # Should return the same proxy object
    assert s1 is s2, "get_settings() should return the same singleton instance"


def test_get_settings_proxy_delegates_correctly():
    """Verify SettingsProxy correctly delegates attribute access.
    
    Feature: config-cleanup
    Validates: Requirement 6.2
    """
    from settings.runtime import get_settings, SettingsProxy
    
    s = get_settings()
    
    # Verify it's a SettingsProxy
    assert isinstance(s, SettingsProxy), f"Expected SettingsProxy, got {type(s).__name__}"
    
    # Verify unwrap() returns the underlying Settings
    unwrapped = s.unwrap()
    assert unwrapped is not None, "unwrap() should not return None"
    assert unwrapped.APP_NAME == s.APP_NAME, "Proxy should delegate APP_NAME correctly"
