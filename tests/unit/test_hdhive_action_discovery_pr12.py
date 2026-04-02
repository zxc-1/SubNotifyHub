from __future__ import annotations

import importlib
from typing import Any

import pytest


def test_hdhive_action_discovery_stage_modules_exist() -> None:
    from tg_bot.features.hdhive import (
        discovery_checkin,
        discovery_chunks,
        discovery_login,
        discovery_resource,
        discovery_scoring,
    )

    assert callable(getattr(discovery_chunks, "extract_static_js_urls", None))
    assert callable(getattr(discovery_chunks, "extract_build_id", None))
    assert callable(getattr(discovery_chunks, "extract_manifest_chunk_paths", None))
    assert callable(getattr(discovery_chunks, "iter_candidates_from_js", None))
    assert callable(getattr(discovery_chunks, "order_chunks_by_frequency", None))
    assert callable(getattr(discovery_scoring, "score_checkin_context", None))
    assert callable(getattr(discovery_scoring, "score_login_context", None))
    assert callable(getattr(discovery_scoring, "score_resource_unlock_context", None))
    assert callable(getattr(discovery_scoring, "score_resource_encrypt_context", None))
    assert callable(getattr(discovery_scoring, "score_resource_decrypt_context", None))
    assert callable(getattr(discovery_scoring, "score_resource_url_context", None))
    assert callable(getattr(discovery_login, "discover_login_action_id", None))
    assert callable(getattr(discovery_checkin, "discover_checkin_action_id", None))
    assert callable(getattr(discovery_resource, "discover_resource_unlock_action_id", None))
    assert callable(getattr(discovery_resource, "discover_resource_url_action_id", None))
    assert callable(getattr(discovery_resource, "discover_resource_cipher_action_id", None))


def test_action_discovery_chunks_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import action_discovery, discovery_chunks

    seen: dict[str, Any] = {}
    marker = {"/_next/static/chunks/login.js"}

    def _fake_extract(html: str) -> set[str]:
        seen["html"] = html
        return marker

    monkeypatch.setattr(discovery_chunks, "extract_static_js_urls", _fake_extract)

    result = action_discovery._extract_static_js_urls("<html>demo</html>")

    assert result is marker
    assert seen["html"] == "<html>demo</html>"


def test_action_discovery_scoring_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import action_discovery, discovery_scoring

    seen: dict[str, Any] = {}

    def _fake_score(ctx: str) -> int:
        seen["ctx"] = ctx
        return 42

    monkeypatch.setattr(discovery_scoring, "score_login_context", _fake_score)

    result = action_discovery._score_login_context("login ctx")

    assert result == 42
    assert seen["ctx"] == "login ctx"


@pytest.mark.parametrize(
    ("module_name", "func_name", "kwargs"),
    [
        ("discovery_login", "discover_login_action_id", {}),
        ("discovery_checkin", "discover_checkin_action_id", {"cookies": {"token": "x"}}),
        (
            "discovery_resource",
            "discover_resource_unlock_action_id",
            {"referer_path": "/movie/demo", "slug": "demo", "cookies": {"token": "x"}},
        ),
        (
            "discovery_resource",
            "discover_resource_url_action_id",
            {"referer_path": "/movie/demo", "slug": "demo", "cookies": {"token": "x"}},
        ),
        (
            "discovery_resource",
            "discover_resource_cipher_action_id",
            {"kind": "encrypt", "referer_path": "/movie/demo", "cookies": {"token": "x"}},
        ),
    ],
)
def test_action_discovery_public_wrappers_delegate(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    func_name: str,
    kwargs: dict[str, Any],
) -> None:
    action_discovery = importlib.import_module("tg_bot.features.hdhive.action_discovery")
    target_module = importlib.import_module(f"tg_bot.features.hdhive.{module_name}")
    seen: dict[str, Any] = {}
    marker = object()

    def _fake_impl(**call_kwargs: Any) -> object:
        seen.update(call_kwargs)
        return marker

    monkeypatch.setattr(target_module, func_name, _fake_impl)

    result = getattr(action_discovery, func_name)(**kwargs)

    assert result is marker
    assert seen == kwargs
