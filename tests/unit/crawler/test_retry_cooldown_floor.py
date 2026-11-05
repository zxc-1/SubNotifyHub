"""立即运行把定时 run 的重试提前时，最早只提前到冷却下限（RETRY_COOLDOWN_FLOOR_S）。

下限要不短于网关所有 profile 的熔断冷却，否则提前的重试会撞上 circuit_open。纯配置检查，不需要事件循环，
所以不放在 test_manual_run_overlap.py（那里整个模块标了 asyncio）。
"""

from __future__ import annotations

from pathlib import Path

from crawler.runs import store as run_store
from web_access.constants import DEFAULT_CIRCUIT_BREAKER_COOLDOWN_SEC


def test_retry_cooldown_floor_covers_every_web_access_profile() -> None:
    import yaml

    profiles = yaml.safe_load(Path("web_access/profiles.yaml").read_text(encoding="utf-8"))["profiles"]
    cooldowns = [int(spec.get("circuit_breaker_cooldown_sec", DEFAULT_CIRCUIT_BREAKER_COOLDOWN_SEC)) for spec in profiles.values()]
    assert run_store.RETRY_COOLDOWN_FLOOR_S >= max([DEFAULT_CIRCUIT_BREAKER_COOLDOWN_SEC, *cooldowns])
