from __future__ import annotations

import asyncio
import threading

from fastapi.testclient import TestClient

from core.bootstrap import create_app
from notifier.errors import RetryableNotifyError


class _FakeDeduper:
    def __init__(self):
        self._seen = set()
        self.mark_calls = 0
        self.is_dup_calls = 0

    def is_duplicate(self, key: str) -> bool:
        self.is_dup_calls += 1
        return key in self._seen

    def mark(self, key: str) -> None:
        self.mark_calls += 1
        self._seen.add(key)


class _FlakyNotifier:
    """Fail once with RetryableNotifyError then succeed."""

    def __init__(self):
        self.calls = 0
        self.last_text = ""
        self._lock = threading.Lock()
        self._event = threading.Event()

    async def send(self, content):  # matches Notifier interface
        with self._lock:
            self.calls += 1
            self.last_text = str(getattr(content, "text", "") or "")
            n = self.calls
        if n == 1:
            raise RetryableNotifyError("simulated 429", not_delivered=True)
        self._event.set()

    def wait_done(self, timeout: float = 1.0) -> bool:
        return self._event.wait(timeout)


class _BlockingNotifier:
    """Block in send() so the worker stays busy and the queue fills."""

    def __init__(self, delay: float = 3.0):
        self.delay = float(delay)

    async def send(self, content):
        await asyncio.sleep(self.delay)


def _sample_payload(item_id: str = "1") -> dict:
    # Minimal payload that can pass pipeline without hitting external IO.
    return {
        "Event": "library.new",
        "LibraryName": "Movies",
        "Item": {
            "Id": item_id,
            "Type": "Movie",
            "Name": "Example",
            # Deliberately omit Path to avoid mediainfo and NFO IO.
        },
    }


def test_webhook_e2e_retry_on_transient_notifier_error(monkeypatch):
    # Fast retries for tests
    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_MAX_RETRY", "3")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_BASE", "0.01")
    monkeypatch.setenv("NOTIFIER_RETRY_BACKOFF_MAX_SEC", "0.02")
    monkeypatch.setenv("NOTIFIER_RETRY_JITTER_RATIO", "0")

    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    flaky = _FlakyNotifier()

    with TestClient(app) as client:
        # Override notifier after startup wiring
        client.app.state.notifier = flaky
        r = client.post("/emby/webhook", json=_sample_payload("11"))
        assert r.status_code == 200
        # New standard response format
        body = r.json()
        assert body.get("success") is True
        assert body.get("data", {}).get("status") == "ACCEPTED"

        # Wait for the retry to succeed (second send)
        assert flaky.wait_done(timeout=1.5)

        # Verify it actually retried
        assert flaky.calls >= 2
        assert flaky.last_text.strip() != ""


def test_webhook_queue_full_does_not_mark_dedup(monkeypatch):
    # Settings validation requires concurrency>=1 and queue>=10.
    # We'll keep the single worker busy so the queue fills deterministically.
    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")

    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    d = _FakeDeduper()

    with TestClient(app) as client:
        client.app.state.deduper = d
        client.app.state.notifier = _BlockingNotifier(delay=3.0)

        # Fill: 1 in-flight (worker) + 10 queued => next enqueue should fail.
        statuses = []
        for i in range(12):
            item_id = str(1000 + i)
            resp = client.post("/emby/webhook", json=_sample_payload(item_id))
            statuses.append(resp.status_code)

        assert statuses.count(503) >= 1

        # Mark calls should equal number of successful enqueues.
        # The failing request must NOT increase mark_calls.
        assert d.mark_calls == statuses.count(200)


def test_webhook_dedup_marks_after_success_and_drops_duplicate(monkeypatch):
    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")

    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    d = _FakeDeduper()

    with TestClient(app) as client:
        client.app.state.deduper = d

        r1 = client.post("/emby/webhook", json=_sample_payload("33"))
        assert r1.status_code == 200
        assert d.mark_calls == 1

        r2 = client.post("/emby/webhook", json=_sample_payload("33"))
        assert r2.status_code == 200
        # New standard response format - check for DUPLICATE status in data
        body = r2.json()
        assert body.get("success") is True
        assert body.get("data", {}).get("status") == "DUPLICATE"
        # It should not mark again
        assert d.mark_calls == 1
