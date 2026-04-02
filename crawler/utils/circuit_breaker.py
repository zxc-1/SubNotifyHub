from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from typing import Any, Dict

from core.env_utils import env_float, env_int


@dataclass
class CircuitPolicy:
    """Circuit breaker tuning."""

    fail_threshold: int = 4
    cool_down_s: float = 60.0
    cool_down_jitter_s: float = 30.0


class CircuitBreaker:
    """A lightweight per-host circuit breaker.

    When a host fails repeatedly (timeout/challenge/deny), we pause further
    requests for a cool-down window to reduce the chance of escalating
    rate limits / bans.
    """

    def __init__(self, policy: CircuitPolicy | None = None):
        self.policy = policy or CircuitPolicy()
        self._lock = asyncio.Lock()
        self._fails: Dict[str, int] = {}
        self._open_until: Dict[str, float] = {}

    async def wait_if_open(self, host: str) -> float:
        h = (host or "").lower().strip()
        if not h:
            return 0.0
        async with self._lock:
            until = float(self._open_until.get(h, 0.0))
        now = time.monotonic()
        if until > now:
            waited = max(0.0, until - now)
            await asyncio.sleep(waited)
            return waited
        return 0.0

    async def record_success(self, host: str) -> None:
        h = (host or "").lower().strip()
        if not h:
            return
        async with self._lock:
            self._fails.pop(h, None)
            self._open_until.pop(h, None)

    async def record_failure(self, host: str) -> None:
        h = (host or "").lower().strip()
        if not h:
            return
        async with self._lock:
            n = int(self._fails.get(h, 0)) + 1
            self._fails[h] = n
            if n >= int(self.policy.fail_threshold):
                cool = float(self.policy.cool_down_s) + random.uniform(0.0, float(self.policy.cool_down_jitter_s))
                self._open_until[h] = time.monotonic() + max(1.0, cool)

    async def snapshot(self, host: str) -> dict[str, float | int | bool]:
        h = (host or "").lower().strip()
        if not h:
            return {"fails": 0, "open_until": 0.0, "cool_down_left_s": 0.0, "is_open": False}
        async with self._lock:
            fails = int(self._fails.get(h, 0))
            until = float(self._open_until.get(h, 0.0))
        now = time.monotonic()
        left = max(0.0, until - now)
        return {
            "fails": fails,
            "open_until": until,
            "cool_down_left_s": left,
            "is_open": bool(left > 0),
        }

    async def snapshot_all_hosts(self) -> dict[str, dict[str, float | int | bool]]:
        async with self._lock:
            hosts = set(self._fails.keys()) | set(self._open_until.keys())
            fails_map = {str(k): int(v) for k, v in self._fails.items()}
            until_map = {str(k): float(v) for k, v in self._open_until.items()}
        now = time.monotonic()
        out: dict[str, dict[str, float | int | bool]] = {}
        for host in hosts:
            until = float(until_map.get(host, 0.0))
            left = max(0.0, until - now)
            out[str(host)] = {
                "fails": int(fails_map.get(host, 0)),
                "open_until": until,
                "cool_down_left_s": left,
                "is_open": bool(left > 0),
            }
        return out


def build_circuit_policy_from_ctx(ctx: dict[str, Any] | None = None) -> CircuitPolicy:
    payload = ctx if isinstance(ctx, dict) else {}
    fail_threshold_raw = payload.get("crawler_circuit_fail_threshold")
    cool_down_raw = payload.get("crawler_circuit_cool_down_s")
    jitter_raw = payload.get("crawler_circuit_cool_down_jitter_s")

    fail_threshold = env_int("CRAWLER_CIRCUIT_FAIL_THRESHOLD", 4)
    if str(fail_threshold_raw or "").strip():
        try:
            fail_threshold = int(fail_threshold_raw)
        except (TypeError, ValueError):
            pass

    cool_down = env_float("CRAWLER_CIRCUIT_COOL_DOWN_S", 60.0)
    if str(cool_down_raw or "").strip():
        try:
            cool_down = float(cool_down_raw)
        except (TypeError, ValueError):
            pass

    jitter = env_float("CRAWLER_CIRCUIT_COOL_DOWN_JITTER_S", 30.0)
    if str(jitter_raw or "").strip():
        try:
            jitter = float(jitter_raw)
        except (TypeError, ValueError):
            pass

    return CircuitPolicy(
        fail_threshold=max(1, int(fail_threshold)),
        cool_down_s=max(1.0, float(cool_down)),
        cool_down_jitter_s=max(0.0, float(jitter)),
    )


_GLOBAL_BREAKERS: Dict[str, CircuitBreaker] = {}


def get_global_circuit_breaker(key: str, policy: CircuitPolicy | None = None) -> CircuitBreaker:
    k = str(key or "").strip().lower() or "default"
    brk = _GLOBAL_BREAKERS.get(k)
    if brk is None:
        brk = CircuitBreaker(policy)
        _GLOBAL_BREAKERS[k] = brk
    return brk


async def get_global_circuit_breaker_status() -> dict[str, dict[str, Any]]:
    """Best-effort snapshots for admin observability.

    Keys follow ``<source>:<host>``; if host cannot be inferred, we return empty host.
    """

    def _guess_host(key: str) -> str:
        if ":" not in key:
            return ""
        _, host = key.split(":", 1)
        return str(host or "").strip().lower()

    out: dict[str, dict[str, Any]] = {}
    for key, breaker in list(_GLOBAL_BREAKERS.items()):
        host = _guess_host(key)
        snap = await breaker.snapshot(host) if host else {"fails": 0, "open_until": 0.0, "cool_down_left_s": 0.0, "is_open": False}
        out[str(key)] = {
            "key": str(key),
            "host": host,
            "fails": int(snap.get("fails") or 0),
            "open_until": float(snap.get("open_until") or 0.0),
            "cool_down_left_s": float(snap.get("cool_down_left_s") or 0.0),
            "is_open": bool(snap.get("is_open")),
            "policy": {
                "fail_threshold": int(getattr(breaker.policy, "fail_threshold", 4) or 4),
                "cool_down_s": float(getattr(breaker.policy, "cool_down_s", 60.0) or 60.0),
                "cool_down_jitter_s": float(getattr(breaker.policy, "cool_down_jitter_s", 30.0) or 30.0),
            },
        }
    return out
