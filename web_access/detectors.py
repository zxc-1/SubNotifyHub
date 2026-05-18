from __future__ import annotations

from crawler.utils.anti_bot import looks_like_challenge
from crawler.utils.page_signals import (
    assess_sehuatang_detail_page,
    assess_sehuatang_list_page,
    has_t66y_positive_signal,
    has_x1080x_positive_signal,
)

from .constants import (
    HTTP_MODE,
    PAGE_STATE_CF_HARD_CHALLENGE,
    PAGE_STATE_CHALLENGE,
    PAGE_STATE_CONSENT,
    PAGE_STATE_EMPTY,
    PAGE_STATE_EXECUTOR_ERROR,
    PAGE_STATE_HTTP_ERROR,
    PAGE_STATE_JS_SHELL,
    PAGE_STATE_LOGIN,
    PAGE_STATE_PARTIAL_RENDER,
    PAGE_STATE_RATE_LIMIT,
    PAGE_STATE_SELECTOR_TIMEOUT,
    PAGE_STATE_SUCCESS,
    PAGE_STATE_TIMEOUT,
    PAGE_STATE_TRANSPORT_ERROR,
    PAGE_STATE_UNKNOWN,
    STEALTH_MODE,
)
from .models import AccessPolicy, PageRequest, PageSnapshot

_LOGIN_STRONG_MARKERS = (
    "请先登录",
    "請先登錄",
    "請先登入",
    "您需要先登录",
    "您需要先登錄",
    "您必须登录",
    "您必須登錄",
    "您必須登入",
    "please login",
    "用户登录",
    "用戶登錄",
)
_LOGIN_WEAK_MARKERS = ("尚未登录", "尚未登錄", "尚未登入", "登录后", "登錄後", "登入後", "sign in", "log in", "login", "password")
_RATE_LIMIT_MARKERS = ("too many requests", "rate limit", "slow down")
_CONSENT_MARKERS = ("cookie consent", "accept cookies", "privacy settings", "consent preferences")
_TIMEOUT_MARKERS = ("timeout", "timed out")
_SOURCE_SPECIFIC_POSITIVE_SIGNAL_SOURCES = {"sehuatang", "t66y", "x1080x"}


class Detector:
    @staticmethod
    def _has_resolved_content_signal(snapshot: PageSnapshot) -> bool:
        metadata = dict(snapshot.metadata or {})
        return bool(metadata.get("selector_found") and metadata.get("challenge_resolved"))

    @staticmethod
    def _has_unresolved_challenge_metadata(snapshot: PageSnapshot) -> bool:
        metadata = dict(snapshot.metadata or {})
        if metadata.get("challenge_resolved") is True:
            return False
        return any(bool(metadata.get(key)) for key in ("challenge_platform_seen", "pat_challenge_seen", "challenge_detected"))

    @staticmethod
    def _requires_positive_content_success_gate(request: PageRequest) -> bool:
        source = str(request.source or "").strip().lower()
        purpose = str(request.purpose or "").strip().lower()
        return source in _SOURCE_SPECIFIC_POSITIVE_SIGNAL_SOURCES and purpose in {"detail", "list"}

    @staticmethod
    def _has_positive_content_signal(snapshot: PageSnapshot, request: PageRequest) -> bool:
        html = str(snapshot.html or "")
        if not html.strip():
            return False

        source = str(request.source or "").strip().lower()
        purpose = str(request.purpose or "").strip().lower()

        if source == "sehuatang":
            assessment = assess_sehuatang_detail_page(html) if purpose == "detail" else assess_sehuatang_list_page(html)
            return bool(assessment.success)

        if source == "t66y":
            return has_t66y_positive_signal(html, purpose=purpose)

        if source == "x1080x":
            candidate_url = str(snapshot.final_url or request.url or "").strip()
            return has_x1080x_positive_signal(html, purpose=purpose, url=candidate_url)

        return False

    @staticmethod
    def is_js_shell(snapshot: PageSnapshot, request: PageRequest) -> bool:
        if snapshot.html is None:
            return False
        html = snapshot.html.lower()
        text = (snapshot.text or "").strip()
        too_little_text = request.require_visible_text and len(text) < 32
        framework_shell = (('id="root"' in html) or ("id='root'" in html) or ('id="app"' in html) or ("id='app'" in html)) and len(text) < 64
        return too_little_text or framework_shell

    @staticmethod
    def is_challenge_page(snapshot: PageSnapshot) -> bool:
        metadata = dict(snapshot.metadata or {})
        if metadata.get("challenge_resolved") and metadata.get("challenge_clearance_seen"):
            return False
        haystack = " ".join(part for part in [snapshot.title or "", snapshot.text or "", snapshot.html or ""] if part).lower()
        if snapshot.status in (403, 429, 503):
            return looks_like_challenge(haystack) or snapshot.status in (429, 503)
        return bool(looks_like_challenge(haystack))

    @staticmethod
    def is_cf_hard_challenge(snapshot: PageSnapshot) -> bool:
        metadata = dict(snapshot.metadata or {})
        cf_mitigated = str(metadata.get("cf_mitigated") or "").strip().lower()
        return bool(snapshot.status == 403 and cf_mitigated == "challenge" and Detector.is_challenge_page(snapshot))

    @staticmethod
    def is_login_page(snapshot: PageSnapshot, request: PageRequest) -> bool:
        final_url = str(snapshot.final_url or "").lower()
        haystack = " ".join(part for part in [snapshot.title or "", snapshot.text or "", snapshot.html or "", final_url] if part).lower()
        html = (snapshot.html or "").lower()
        resolved_content_hit = Detector._has_resolved_content_signal(snapshot)
        positive_content_hit = Detector._has_positive_content_signal(snapshot, request)
        login_route_hit = "/login" in final_url or "member.php?mod=logging" in final_url
        explicit_login_gate = any(marker in haystack for marker in _LOGIN_STRONG_MARKERS)
        if positive_content_hit:
            return False
        if login_route_hit:
            return True
        if ("type='password'" in html) or ('type="password"' in html):
            return not resolved_content_hit
        if explicit_login_gate:
            return True
        if resolved_content_hit or positive_content_hit:
            return False
        return any(marker in haystack for marker in _LOGIN_WEAK_MARKERS)

    @staticmethod
    def is_rate_limited(snapshot: PageSnapshot) -> bool:
        haystack = " ".join(part for part in [snapshot.title or "", snapshot.text or "", snapshot.html or ""] if part).lower()
        return snapshot.status == 429 or any(marker in haystack for marker in _RATE_LIMIT_MARKERS)

    @staticmethod
    def is_consent_page(snapshot: PageSnapshot) -> bool:
        haystack = " ".join(part for part in [snapshot.title or "", snapshot.text or "", snapshot.html or ""] if part).lower()
        return any(marker in haystack for marker in _CONSENT_MARKERS)

    @staticmethod
    def is_timeout(snapshot: PageSnapshot) -> bool:
        haystack = " ".join(snapshot.errors or []).lower()
        return any(marker in haystack for marker in _TIMEOUT_MARKERS)

    @staticmethod
    def is_transport_error(snapshot: PageSnapshot) -> bool:
        no_content = not any([snapshot.html, snapshot.text, snapshot.title])
        return bool(snapshot.errors) and no_content and snapshot.status is None

    @staticmethod
    def is_selector_timeout(snapshot: PageSnapshot, request: PageRequest) -> bool:
        if not request.wait_selector:
            return False
        if snapshot.metadata.get("selector_found") is True:
            return False
        if snapshot.metadata.get("selector_wait_attempted") is True:
            return True
        return False

    @staticmethod
    def is_partial_render(snapshot: PageSnapshot, request: PageRequest) -> bool:
        if not request.wait_selector:
            return False
        if snapshot.metadata.get("selector_found", False):
            return False
        return bool(snapshot.html or snapshot.text or snapshot.title)

    def classify(self, snapshot: PageSnapshot, request: PageRequest) -> str:  # noqa: C901  # modularity: ignore
        positive_content_hit = self._has_positive_content_signal(snapshot, request)
        resolved_content_hit = self._has_resolved_content_signal(snapshot)

        if snapshot.errors:
            if self.is_timeout(snapshot):
                return PAGE_STATE_TIMEOUT
            if self._has_unresolved_challenge_metadata(snapshot):
                if self.is_cf_hard_challenge(snapshot):
                    return PAGE_STATE_CF_HARD_CHALLENGE
                return PAGE_STATE_CHALLENGE
            if self.is_transport_error(snapshot):
                return PAGE_STATE_TRANSPORT_ERROR
            if snapshot.html is None:
                return PAGE_STATE_EXECUTOR_ERROR

        if snapshot.status is not None and int(snapshot.status) >= 400:
            if self.is_rate_limited(snapshot):
                return PAGE_STATE_RATE_LIMIT
            if self.is_login_page(snapshot, request):
                return PAGE_STATE_LOGIN
            if self.is_cf_hard_challenge(snapshot):
                return PAGE_STATE_CF_HARD_CHALLENGE
            if self.is_challenge_page(snapshot):
                return PAGE_STATE_CHALLENGE
            return PAGE_STATE_HTTP_ERROR

        if self.is_rate_limited(snapshot):
            return PAGE_STATE_RATE_LIMIT
        if self.is_login_page(snapshot, request):
            return PAGE_STATE_LOGIN
        if self.is_cf_hard_challenge(snapshot):
            return PAGE_STATE_CF_HARD_CHALLENGE
        if self._requires_positive_content_success_gate(request) and (resolved_content_hit or positive_content_hit):
            return PAGE_STATE_SUCCESS
        if self.is_challenge_page(snapshot):
            return PAGE_STATE_CHALLENGE
        if self.is_consent_page(snapshot):
            return PAGE_STATE_CONSENT
        if self.is_selector_timeout(snapshot, request):
            if positive_content_hit:
                return PAGE_STATE_SUCCESS
            return PAGE_STATE_PARTIAL_RENDER if self.is_partial_render(snapshot, request) else PAGE_STATE_SELECTOR_TIMEOUT
        if self.is_js_shell(snapshot, request):
            return PAGE_STATE_JS_SHELL
        text = (snapshot.text or "").strip()
        if request.require_visible_text and not text:
            return PAGE_STATE_EMPTY
        if self._requires_positive_content_success_gate(request):
            if resolved_content_hit or positive_content_hit:
                return PAGE_STATE_SUCCESS
            return PAGE_STATE_UNKNOWN
        return PAGE_STATE_SUCCESS if snapshot.html or snapshot.text or snapshot.title else PAGE_STATE_UNKNOWN

    @staticmethod
    def fallback_reason(page_state: str) -> str | None:
        mapping = {
            PAGE_STATE_JS_SHELL: "js_shell_requires_browser",
            PAGE_STATE_CF_HARD_CHALLENGE: "cf_hard_challenge",
            PAGE_STATE_CHALLENGE: "challenge_detected",
            PAGE_STATE_RATE_LIMIT: "rate_limited",
            PAGE_STATE_SELECTOR_TIMEOUT: "selector_timeout",
            PAGE_STATE_PARTIAL_RENDER: "partial_render",
            PAGE_STATE_TIMEOUT: "timeout",
            PAGE_STATE_TRANSPORT_ERROR: "transport_error",
            PAGE_STATE_HTTP_ERROR: "http_error",
            PAGE_STATE_EXECUTOR_ERROR: "executor_error",
            PAGE_STATE_EMPTY: "empty_result",
            PAGE_STATE_UNKNOWN: "unknown_result",
            PAGE_STATE_LOGIN: None,
            PAGE_STATE_CONSENT: None,
            PAGE_STATE_SUCCESS: None,
        }
        return mapping.get(page_state)

    def should_fallback(self, snapshot: PageSnapshot, request: PageRequest, policy: AccessPolicy) -> str | None:
        page_state = snapshot.page_state or self.classify(snapshot, request)
        if page_state in (PAGE_STATE_SUCCESS, PAGE_STATE_LOGIN, PAGE_STATE_CONSENT, PAGE_STATE_CF_HARD_CHALLENGE):
            return None
        if snapshot.mode == HTTP_MODE:
            metadata = dict(snapshot.metadata or {})
            if (
                metadata.get("challenge_kind") == "sehuatang_safe_gate"
                and int(metadata.get("http_retry_count") or 0) <= 0
                and not bool(metadata.get("http_retry_exhausted"))
            ):
                return None
            if policy.allow_stealth_fallback:
                return STEALTH_MODE
            return None
        return None
