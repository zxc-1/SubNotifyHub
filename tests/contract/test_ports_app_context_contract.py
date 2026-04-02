from __future__ import annotations

import pytest

from ports import app_context


class DummyCtx:
    def __init__(self):
        self.poster_cache = object()
        self.recent_store = object()
        self.deduper = object()
        self.notifier = object()
        self.notifier_worker = object()
        self.share_resolver_repo = object()


@pytest.fixture(autouse=True)
def _isolate_app_context_singleton():
    """Keep tests deterministic even if other modules set global AppContext."""
    app_context.set_ctx(None)
    try:
        yield
    finally:
        app_context.set_ctx(None)


def test_app_context_bind_and_reset():
    ctx = DummyCtx()
    token = app_context.bind_ctx(ctx)
    try:
        got = app_context.get_ctx()
        assert got is ctx
    finally:
        app_context.reset_ctx(token)
    assert app_context.get_ctx_optional() is None


def test_app_context_singleton_fallback():
    ctx = DummyCtx()
    app_context.set_ctx(ctx)
    try:
        assert app_context.get_ctx() is ctx
    finally:
        app_context.set_ctx(None)
