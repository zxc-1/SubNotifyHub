from __future__ import annotations

import pytest

from core.db.pool_config import PoolConfig
from core.exceptions.base import ValidationError


@pytest.mark.parametrize("invalid_interval", [0.0, -1.0])
def test_pool_config_rejects_non_positive_health_check_interval(invalid_interval: float) -> None:
    """PoolConfig should enforce health_check_interval as a positive interval."""

    with pytest.raises(ValidationError, match="health_check_interval must be > 0"):
        PoolConfig(health_check_interval=invalid_interval)
