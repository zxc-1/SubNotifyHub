from __future__ import annotations

import textwrap

from web_access.models import AccessPolicy, PageRequest
from web_access.policies import PolicyResolver


def test_policy_resolver_supports_multiple_stealth_backends_and_explicit_override(tmp_path) -> None:
    config_path = tmp_path / "profiles.yaml"
    config_path.write_text(
        textwrap.dedent(
            """
            profiles:
              default:
                primary_mode: http
                allow_stealth_fallback: true
                timeout_ms: 15000
                stealth_backend: undetected_chromedriver
                allowed_stealth_backends: [undetected_chromedriver, cloakbrowser]
                undetected_chromedriver:
                  headless: true
                cloakbrowser:
                  headless: true
            backend_capabilities:
              undetected_chromedriver:
                persistent_session: 3
                js_heavy: 3
                fast_boot: 1
              cloakbrowser:
                persistent_session: 3
                js_heavy: 3
                fast_boot: 1
            domain_rules:
              - source: x1080x
                host_suffix: agaghhh.cc
                profile: default
                owner: crawler
            """
        ),
        encoding="utf-8",
    )

    resolver = PolicyResolver(config_path=str(config_path))
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        purpose="list",
        session_key="x1080x:list",
    )
    policy = resolver.resolve_policy(request)

    assert policy.stealth_backend == "undetected_chromedriver"
    assert policy.allowed_stealth_backends == ("undetected_chromedriver", "cloakbrowser")
    assert policy.stealth_configs["undetected_chromedriver"]["headless"] is True
    assert policy.stealth_configs["cloakbrowser"]["headless"] is True
    assert resolver.resolve_stealth_backend(request, policy) in {"undetected_chromedriver", "cloakbrowser"}
    assert (
        resolver.resolve_stealth_backend(
            PageRequest(
                source="x1080x",
                url=request.url,
                purpose="list",
                session_key="x1080x:list",
                stealth_backend="cloakbrowser",
            ),
            policy,
        )
        == "cloakbrowser"
    )

    rows = resolver.list_domain_rules()
    assert rows[0]["allowed_stealth_backends"] == ["undetected_chromedriver", "cloakbrowser"]


def test_policy_resolver_host_suffix_matches_domain_boundary(tmp_path) -> None:
    config_path = tmp_path / "profiles.yaml"
    config_path.write_text(
        textwrap.dedent(
            """
            profiles:
              default:
                primary_mode: http
                allow_stealth_fallback: true
                timeout_ms: 15000
                stealth_backend: undetected_chromedriver
                allowed_stealth_backends: [undetected_chromedriver]
              x1080x:
                primary_mode: http
                allow_stealth_fallback: true
                timeout_ms: 15000
                stealth_backend: undetected_chromedriver
                allowed_stealth_backends: [undetected_chromedriver]
            domain_rules:
              - source: x1080x
                host_suffix: agaghhh.cc
                profile: x1080x
                owner: crawler
            """
        ),
        encoding="utf-8",
    )

    resolver = PolicyResolver(config_path=str(config_path))

    assert resolver.resolve_policy(PageRequest(source="x1080x", url="https://agaghhh.cc/list", purpose="list")).name == "x1080x"
    assert resolver.resolve_policy(PageRequest(source="x1080x", url="https://www.agaghhh.cc/list", purpose="list")).name == "x1080x"
    assert resolver.resolve_policy(PageRequest(source="x1080x", url="https://evilagaghhh.cc/list", purpose="list")).name == "default"


def test_policy_resolver_parses_string_false_boolean_fields(tmp_path) -> None:
    config_path = tmp_path / "profiles.yaml"
    config_path.write_text(
        textwrap.dedent(
            """
            profiles:
              default:
                primary_mode: http
                allow_stealth_fallback: "false"
                use_session: "false"
                session_required: "false"
                default_require_visible_text: "false"
                timeout_ms: 15000
                stealth_backend: undetected_chromedriver
                allowed_stealth_backends: [undetected_chromedriver]
            domain_rules:
              - host: example.com
                profile: default
                use_session: "false"
                session_required: "false"
                require_visible_text: "false"
            """
        ),
        encoding="utf-8",
    )

    resolver = PolicyResolver(config_path=str(config_path))
    policy = resolver.resolve_policy(PageRequest(source="demo", url="https://example.com/", purpose="list"))

    assert policy.allow_stealth_fallback is False
    assert policy.use_session is False
    assert policy.session_required is False
    assert policy.default_require_visible_text is False


def test_policy_resolver_keeps_challenge_runtime_hints() -> None:
    resolver = PolicyResolver()

    hints = resolver.sanitize_runtime_hints(
        {
            "challenge_retry_interval_ms": 700,
            "challenge_max_verify_clicks": 3,
            "challenge_click_verify": True,
            "challenge_reload_on_clearance": True,
            "challenge_verify_tabs": 1,
            "challenge_verify_max_tabs": 3,
            "unknown_flag": "drop-me",
        }
    )

    assert hints == {
        "challenge_retry_interval_ms": 700,
        "challenge_max_verify_clicks": 3,
        "challenge_click_verify": True,
        "challenge_reload_on_clearance": True,
        "challenge_verify_tabs": 1,
        "challenge_verify_max_tabs": 3,
    }


def test_access_policy_defaults_prefer_uc_and_keep_cloak_fallback() -> None:
    policy = AccessPolicy(
        name="default",
        primary_mode="http",
        allow_stealth_fallback=True,
        timeout_ms=15000,
    )

    assert policy.stealth_backend == "undetected_chromedriver"
    assert policy.allowed_stealth_backends == ("undetected_chromedriver", "cloakbrowser")


def test_x1080x_profile_prefers_cloak_backend_and_keeps_uc_fallback() -> None:
    resolver = PolicyResolver()
    request = PageRequest(
        source="x1080x",
        url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
        purpose="list",
        session_key="x1080x:list:agaghhh.cc",
    )

    policy = resolver.resolve_policy(request)

    assert policy.stealth_backend == "cloakbrowser"
    assert policy.allowed_stealth_backends == ("cloakbrowser", "undetected_chromedriver")
    assert policy.stealth_configs["cloakbrowser"]["headless"] is True
    assert policy.stealth_configs["undetected_chromedriver"]["headless"] is False
    assert policy.default_runtime_hints["wait_until"] == "load"
    assert policy.default_runtime_hints["settle_ms"] == 1300
    assert policy.default_runtime_hints["challenge_wait_ms"] == 20000
    assert policy.default_runtime_hints["wait_selector_timeout_ms"] == 8000
    assert resolver.resolve_stealth_backends(request, policy) == ("cloakbrowser", "undetected_chromedriver")
    assert resolver.resolve_stealth_backend(request, policy) == "cloakbrowser"
