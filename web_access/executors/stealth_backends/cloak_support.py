from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.suppress import suppress


@dataclass(slots=True)
class ChallengeTraceState:
    pat_challenge_seen: bool = False
    pat_statuses: list[int] = field(default_factory=list)
    challenge_console_messages: list[str] = field(default_factory=list)
    challenge_response_urls: list[str] = field(default_factory=list)
    challenge_request_failures: list[dict[str, str]] = field(default_factory=list)
    challenge_platform_seen: bool = False

    def to_metadata(self) -> dict[str, Any]:
        return {
            "pat_challenge_seen": self.pat_challenge_seen,
            "pat_statuses": list(self.pat_statuses),
            "challenge_console_messages": list(self.challenge_console_messages),
            "challenge_response_urls": list(self.challenge_response_urls),
            "challenge_request_failures": list(self.challenge_request_failures),
            "challenge_platform_seen": self.challenge_platform_seen,
        }


@dataclass(slots=True)
class ChallengeResolutionState:
    html: str | None
    text: str | None
    title: str | None
    challenge_detected: bool
    challenge_resolved: bool
    challenge_clearance_seen: bool
    challenge_reload_attempted: bool
    challenge_wait_attempted: bool
    challenge_click_attempts: int
    challenge_click_methods: list[str]
    challenge_title_before: str | None
    challenge_title_after: str | None
    turnstile_token: str | None
    turnstile_token_source: str | None
    turnstile_iframe_seen: bool
    challenge_frame_count: int

    def to_metadata(self) -> dict[str, Any]:
        return {
            "challenge_detected": self.challenge_detected,
            "challenge_resolved": self.challenge_resolved,
            "challenge_clearance_seen": self.challenge_clearance_seen,
            "challenge_reload_attempted": self.challenge_reload_attempted,
            "challenge_wait_attempted": self.challenge_wait_attempted,
            "challenge_click_attempts": self.challenge_click_attempts,
            "challenge_click_methods": list(self.challenge_click_methods),
            "challenge_title_before": self.challenge_title_before,
            "challenge_title_after": self.challenge_title_after,
            "turnstile_token": self.turnstile_token,
            "turnstile_token_source": self.turnstile_token_source,
            "turnstile_iframe_seen": self.turnstile_iframe_seen,
            "challenge_frame_count": self.challenge_frame_count,
        }


@dataclass(slots=True)
class CloakEffectiveConfig:
    values: dict[str, Any]
    internal_strategies: list[str]


def append_recent(items: list[Any], value: Any, *, limit: int = 12) -> None:
    items.append(value)
    if len(items) > limit:
        del items[:-limit]


def coerce_bool(value: Any, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


def _attr_as_string(target: Any, attr: str) -> str:
    value = getattr(target, attr, "")
    if callable(value):
        try:
            value = value()
        except Exception:
            value = ""
    return str(value or "")


def _response_status(response: Any) -> int | None:
    value = getattr(response, "status", None)
    if callable(value):
        try:
            value = value()
        except Exception:
            value = None
    try:
        return int(value) if value is not None else None
    except Exception:
        return None


def _request_failure_text(request: Any) -> str:
    failure = getattr(request, "failure", None)
    if callable(failure):
        try:
            failure = failure()
        except Exception:
            failure = None
    if isinstance(failure, dict):
        return str(failure.get("errorText") or "")
    return str(failure or "")


def _attach_trace_handler(page: Any, event: str, handler: Any, *, site: str) -> None:
    try:
        page.on(event, handler)
    except Exception as exc:
        suppress(site=site, exc=exc, fallback=None)


def build_challenge_trace(page: Any) -> ChallengeTraceState:
    trace = ChallengeTraceState()
    if page is None or not hasattr(page, "on"):
        return trace

    def _on_console(message: Any) -> None:
        text = _attr_as_string(message, "text").strip()
        if not text:
            return
        append_recent(trace.challenge_console_messages, text)
        if "private access token" in text.lower():
            trace.pat_challenge_seen = True

    def _on_response(response: Any) -> None:
        url = _attr_as_string(response, "url")
        if not url:
            return
        lowered = url.lower()
        if "challenge-platform" in lowered or "turnstile" in lowered or "cloudflare" in lowered:
            trace.challenge_platform_seen = True
            append_recent(trace.challenge_response_urls, url)
        if "/pat/" not in lowered:
            return
        trace.pat_challenge_seen = True
        status = _response_status(response)
        if status is not None:
            append_recent(trace.pat_statuses, status)

    def _on_request_failed(request: Any) -> None:
        url = _attr_as_string(request, "url")
        failure = _request_failure_text(request).strip()
        if not url and not failure:
            return
        append_recent(trace.challenge_request_failures, {"url": url, "failure": failure})

    _attach_trace_handler(
        page,
        "console",
        _on_console,
        site="web_access/cloak_backend:attach_console_handler",
    )
    _attach_trace_handler(
        page,
        "response",
        _on_response,
        site="web_access/cloak_backend:attach_response_handler",
    )
    _attach_trace_handler(
        page,
        "requestfailed",
        _on_request_failed,
        site="web_access/cloak_backend:attach_requestfailed_handler",
    )

    return trace
