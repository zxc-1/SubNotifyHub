from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from statistics import mean

from .models import PageSnapshot


def _percentile(values: list[float], q: float) -> float:
    sample = sorted(float(v) for v in values)
    if not sample:
        return 0.0
    if len(sample) == 1:
        return sample[0]
    idx = round((len(sample) - 1) * q)
    idx = max(0, min(int(idx), len(sample) - 1))
    return sample[idx]


@dataclass(slots=True)
class _MetricBucket:
    source: str
    host: str
    policy_name: str
    total: int = 0
    success: int = 0
    challenge: int = 0
    fallback_depth_sum: float = 0.0
    session_reuse_count: int = 0
    session_refresh_count: int = 0
    max_attempt: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    page_states: Counter[str] = field(default_factory=Counter)
    failure_reasons: Counter[str] = field(default_factory=Counter)


class GatewayMetrics:
    def __init__(self, *, max_recent: int = 50) -> None:
        self._total = 0
        self._success = 0
        self._fallback_depth_sum = 0.0
        self._cache_hits = 0
        self._session_reuse_count = 0
        self._session_refresh_count = 0
        self._challenge_count = 0
        self._max_attempt = 0
        self._page_states: Counter[str] = Counter()
        self._modes: Counter[str] = Counter()
        self._latencies_ms: list[float] = []
        self._failure_reasons: Counter[str] = Counter()
        self._recent: deque[dict[str, object]] = deque(maxlen=max_recent)
        self._buckets: dict[tuple[str, str, str], _MetricBucket] = {}

    def record(
        self,
        *,
        source: str,
        host: str,
        policy_name: str,
        snapshot: PageSnapshot,
        cache_hit: bool = False,
        fallback_depth: float = 0.0,
        session_reused: bool = False,
        session_refresh: bool = False,
    ) -> None:
        latency = float(snapshot.metadata.get("timing_total_ms") or 0.0)
        page_state = str(snapshot.page_state or "unknown")
        attempt_count = max(1, int(snapshot.metadata.get("attempt_index") or 1))
        is_challenge = bool(snapshot.metadata.get("challenge_seen_in_chain")) or page_state in {"challenge", "cf_hard_challenge"}
        self._total += 1
        self._success += 1 if snapshot.ok else 0
        self._fallback_depth_sum += max(0.0, float(fallback_depth or 0.0))
        self._cache_hits += 1 if cache_hit else 0
        self._session_reuse_count += 1 if session_reused else 0
        self._session_refresh_count += 1 if session_refresh else 0
        self._challenge_count += 1 if is_challenge else 0
        self._max_attempt = max(self._max_attempt, attempt_count)
        self._page_states[page_state] += 1
        self._modes[str(snapshot.mode or "unknown")] += 1
        self._latencies_ms.append(latency)
        failure_reasons = [str(reason) for reason in (snapshot.metadata.get("failure_reasons_in_chain") or []) if str(reason)]
        if not failure_reasons and not snapshot.ok:
            failure_reasons = [page_state]
        self._failure_reasons.update(failure_reasons)
        bucket_key = (source, host, policy_name)
        bucket = self._buckets.get(bucket_key)
        if bucket is None:
            bucket = _MetricBucket(source=source, host=host, policy_name=policy_name)
            self._buckets[bucket_key] = bucket
        bucket.total += 1
        bucket.success += 1 if snapshot.ok else 0
        bucket.challenge += 1 if is_challenge else 0
        bucket.fallback_depth_sum += max(0.0, float(fallback_depth or 0.0))
        bucket.session_reuse_count += 1 if session_reused else 0
        bucket.session_refresh_count += 1 if session_refresh else 0
        bucket.max_attempt = max(bucket.max_attempt, attempt_count)
        bucket.latencies_ms.append(latency)
        bucket.page_states[page_state] += 1
        bucket.failure_reasons.update(failure_reasons)
        self._recent.append(
            {
                "source": source,
                "host": host,
                "policy_name": policy_name,
                "mode": snapshot.mode,
                "page_state": page_state,
                "ok": snapshot.ok,
                "status": snapshot.status,
                "latency_ms": latency,
                "cache_hit": cache_hit,
                "session_reused": session_reused,
                "session_refresh": session_refresh,
                "attempt_count": attempt_count,
            }
        )

    def summary(self) -> dict[str, object]:
        total = max(0, self._total)
        rows = [
            {
                "source": bucket.source,
                "host": bucket.host,
                "policy_name": bucket.policy_name,
                "total": int(bucket.total),
                "success_rate": round(float(bucket.success) / float(bucket.total), 4) if bucket.total else 0.0,
                "challenge_rate": round(float(bucket.challenge) / float(bucket.total), 4) if bucket.total else 0.0,
                "fallback_depth": round(float(bucket.fallback_depth_sum) / float(bucket.total), 4) if bucket.total else 0.0,
                "session_reuse_count": int(bucket.session_reuse_count),
                "session_refresh_count": int(bucket.session_refresh_count),
                "max_attempt": int(bucket.max_attempt),
                "latency_p95_ms": round(_percentile(bucket.latencies_ms, 0.95), 3),
                "page_states": dict(bucket.page_states),
                "failure_reason_top": [{"reason": str(reason), "count": int(count)} for reason, count in bucket.failure_reasons.most_common(3)],
            }
            for bucket in self._buckets.values()
        ]
        rows.sort(key=lambda row: (-int(row["total"]), str(row["source"]), str(row["host"])))
        return {
            "totals": {
                "total": total,
                "success_rate": round(float(self._success) / float(total), 4) if total else 0.0,
                "challenge_rate": round(float(self._challenge_count) / float(total), 4) if total else 0.0,
                "fallback_depth": round(float(self._fallback_depth_sum) / float(total), 4) if total else 0.0,
                "cache_hit_count": int(self._cache_hits),
                "session_reuse_count": int(self._session_reuse_count),
                "session_refresh_count": int(self._session_refresh_count),
                "max_attempt": int(self._max_attempt),
                "latency_mean_ms": round(mean(self._latencies_ms), 3) if self._latencies_ms else 0.0,
                "latency_p50_ms": round(_percentile(self._latencies_ms, 0.5), 3),
                "latency_p95_ms": round(_percentile(self._latencies_ms, 0.95), 3),
                "failure_reason_top": [{"reason": str(reason), "count": int(count)} for reason, count in self._failure_reasons.most_common(5)],
            },
            "rows": rows,
            "mode_distribution": dict(self._modes),
            "page_state_distribution": dict(self._page_states),
            "recent": list(self._recent),
        }
