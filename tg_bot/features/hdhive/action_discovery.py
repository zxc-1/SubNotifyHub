"""HDHive actionId discovery facade.

旧入口、旧 helper 名称继续保留，真实逻辑已拆到：
- discovery_chunks
- discovery_scoring
- discovery_login
- discovery_checkin
- discovery_resource
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class ActionDiscoveryResult:
    action_id: str
    build_id: str | None
    score: int
    chunks_scanned: int
    candidates_seen: int
    ts: int


def _extract_static_js_urls(html: str) -> set[str]:
    from .discovery_chunks import extract_static_js_urls

    return extract_static_js_urls(html)


def _extract_build_id(html: str) -> str | None:
    from .discovery_chunks import extract_build_id

    return extract_build_id(html)


def _extract_manifest_chunk_paths(js: str) -> set[str]:
    from .discovery_chunks import extract_manifest_chunk_paths

    return extract_manifest_chunk_paths(js)


def _iter_candidates_from_js(js: str) -> set[str]:
    from .discovery_chunks import iter_candidates_from_js

    return iter_candidates_from_js(js)


def _order_chunks_by_frequency(html: str, chunks: Iterable[str]) -> list[str]:
    from .discovery_chunks import order_chunks_by_frequency

    return order_chunks_by_frequency(html, chunks)


def _score_checkin_context(ctx: str) -> int:
    from .discovery_scoring import score_checkin_context

    return score_checkin_context(ctx)


def _score_login_context(ctx: str) -> int:
    from .discovery_scoring import score_login_context

    return score_login_context(ctx)


def _score_resource_unlock_context(ctx: str) -> int:
    from .discovery_scoring import score_resource_unlock_context

    return score_resource_unlock_context(ctx)


def _score_resource_encrypt_context(ctx: str) -> int:
    from .discovery_scoring import score_resource_encrypt_context

    return score_resource_encrypt_context(ctx)


def _score_resource_decrypt_context(ctx: str) -> int:
    from .discovery_scoring import score_resource_decrypt_context

    return score_resource_decrypt_context(ctx)


def _score_resource_url_context(ctx: str) -> int:
    from .discovery_scoring import score_resource_url_context

    return score_resource_url_context(ctx)


def _build_router_state_tree_login_auth_safe() -> str:
    from .discovery_login import build_router_state_tree_login_auth_safe

    return build_router_state_tree_login_auth_safe()


def _probe_login_action_exists(*, action_id: str, redirect: str = "/user/dashboard") -> tuple[bool, dict]:
    from .discovery_login import probe_login_action_exists

    return probe_login_action_exists(action_id=action_id, redirect=redirect)


def _build_router_state_tree_dashboard_app_safe() -> str:
    from .discovery_checkin import build_router_state_tree_dashboard_app_safe

    return build_router_state_tree_dashboard_app_safe()


def _probe_checkin_action_exists(*, action_id: str, cookies: dict[str, str]) -> tuple[bool, dict]:
    from .discovery_checkin import probe_checkin_action_exists

    return probe_checkin_action_exists(action_id=action_id, cookies=cookies)


def discover_checkin_action_id(*, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    from .discovery_checkin import discover_checkin_action_id as _discover_checkin_action_id

    return _discover_checkin_action_id(cookies=cookies)


def discover_login_action_id() -> ActionDiscoveryResult | None:
    from .discovery_login import discover_login_action_id as _discover_login_action_id

    return _discover_login_action_id()


def _probe_action_exists_on_route(*, action_id: str, referer_path: str, cookies: dict[str, str], payload_arg: str) -> tuple[bool, dict]:
    from .discovery_resource import probe_action_exists_on_route

    return probe_action_exists_on_route(
        action_id=action_id,
        referer_path=referer_path,
        cookies=cookies,
        payload_arg=payload_arg,
    )


def _parse_flight_line1(resp_text: str):
    from .discovery_resource import parse_flight_line1

    return parse_flight_line1(resp_text)


def discover_resource_unlock_action_id(*, referer_path: str, slug: str, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    from .discovery_resource import discover_resource_unlock_action_id as _discover_resource_unlock_action_id

    return _discover_resource_unlock_action_id(referer_path=referer_path, slug=slug, cookies=cookies)


def discover_resource_url_action_id(*, referer_path: str, slug: str, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    from .discovery_resource import discover_resource_url_action_id as _discover_resource_url_action_id

    return _discover_resource_url_action_id(referer_path=referer_path, slug=slug, cookies=cookies)


def discover_resource_cipher_action_id(*, kind: str, referer_path: str, cookies: dict[str, str]) -> ActionDiscoveryResult | None:
    from .discovery_resource import discover_resource_cipher_action_id as _discover_resource_cipher_action_id

    return _discover_resource_cipher_action_id(kind=kind, referer_path=referer_path, cookies=cookies)
