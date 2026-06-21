from __future__ import annotations

import pytest

from core.env_utils import env_float


@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_env_float_returns_default_for_non_finite_values(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_FLOAT", value)

    assert env_float("TEST_FLOAT", default=3.14) == 3.14
