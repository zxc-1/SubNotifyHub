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


def test_cipher_discovery_uses_named_layout_action_before_broad_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import discovery_resource

    action_id = "4" + "0" * 39
    layout_chunk = "/_next/static/chunks/app/layout-live.js"
    unrelated_chunk = "/_next/static/chunks/111-unrelated.js"
    fetched: list[str] = []
    js = 'let action=(0,n.createServerReference)("' + action_id + '",n.callServer,void 0,n.findSourceMapURL,"encrypte")'

    monkeypatch.setattr(
        discovery_resource,
        "_fetch_resource_page",
        lambda **_kwargs: ("https://hdhive.com/resource/demo", "<html />", "build-live"),
    )
    monkeypatch.setattr(
        discovery_resource,
        "_load_resource_chunks",
        lambda **_kwargs: {unrelated_chunk, layout_chunk},
    )

    def _fetch_chunk_text(chunk_url: str) -> str:
        fetched.append(chunk_url)
        return js if chunk_url == layout_chunk else ""

    monkeypatch.setattr(discovery_resource, "_fetch_chunk_text", _fetch_chunk_text)
    monkeypatch.setattr(
        discovery_resource,
        "probe_action_exists_on_route",
        lambda **_kwargs: (True, {"status_code": 200}),
    )
    monkeypatch.setattr(
        discovery_resource,
        "_scan_resource_candidates",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("broad scan must not run")),
    )

    result = discovery_resource.discover_resource_cipher_action_id(
        kind="encrypt",
        referer_path="/resource/115/demo",
        cookies={"token": "session"},
    )

    assert result is not None
    assert result.action_id == action_id
    assert fetched == [layout_chunk]


def test_cipher_discovery_reuses_layout_text_when_named_action_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import discovery_resource

    action_id = "4" + "1" * 39
    layout_chunk = "/_next/static/chunks/app/layout-live.js"
    unrelated_chunk = "/_next/static/chunks/111-unrelated.js"
    fetched: list[str] = []
    prefetched_seen: dict[str, object] = {}

    monkeypatch.setattr(
        discovery_resource,
        "_fetch_resource_page",
        lambda **_kwargs: ("https://hdhive.com/resource/demo", "<html />", "build-live"),
    )
    monkeypatch.setattr(
        discovery_resource,
        "_load_resource_chunks",
        lambda **_kwargs: {unrelated_chunk, layout_chunk},
    )

    def _fetch_chunk_text(chunk_url: str) -> str:
        fetched.append(chunk_url)
        return "layout-without-a-named-action" if chunk_url == layout_chunk else ""

    monkeypatch.setattr(discovery_resource, "_fetch_chunk_text", _fetch_chunk_text)

    def _scan(**kwargs: object):
        prefetched_seen.update(kwargs)
        return ({action_id: 10}, {action_id: 1}, 2, 1)

    monkeypatch.setattr(discovery_resource, "_scan_resource_candidates", _scan)
    monkeypatch.setattr(
        discovery_resource,
        "_pick_verified_cipher_candidate",
        lambda **_kwargs: ((action_id, 10), 1),
    )

    result = discovery_resource.discover_resource_cipher_action_id(
        kind="encrypt",
        referer_path="/resource/115/demo",
        cookies={"token": "session"},
    )

    assert result is not None
    assert result.action_id == action_id
    assert fetched == [layout_chunk]
    assert prefetched_seen["prefetched_chunks"] == {layout_chunk: "layout-without-a-named-action"}
