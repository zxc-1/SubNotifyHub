from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions, RapidOptions, build_effective_options
from services.netdisk_rapid.sanitization import redact_sensitive_text


def test_effective_options_clamp_global_and_request_limits():
    global_options = RapidGlobalOptions(
        allow_hybrid_hash=True,
        hybrid_max_bytes=1000,
        upload_fallback_enabled=True,
        upload_fallback_max_bytes=500,
        batch_max_concurrency=4,
    )
    request = RapidBatchOptions(
        allow_hybrid_hash=True,
        allow_upload_fallback=True,
        upload_fallback_max_bytes=900,
        hybrid_max_bytes=2000,
        recursive=True,
        concurrency=99,
    )
    effective = build_effective_options(global_options, request)
    assert effective.allow_hybrid_hash is True
    assert effective.hybrid_max_bytes == 1000
    assert effective.allow_upload_fallback is True
    assert effective.upload_fallback_max_bytes == 500
    assert effective.concurrency == 4


def test_effective_options_treat_boolean_byte_limits_as_disabled():
    effective = build_effective_options(
        RapidGlobalOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=True,
            upload_fallback_enabled=True,
            upload_fallback_max_bytes=True,
        ),
        RapidBatchOptions(allow_hybrid_hash=True, allow_upload_fallback=True),
    )

    assert effective.hybrid_max_bytes == 0
    assert effective.upload_fallback_max_bytes == 0


def test_effective_options_treat_request_boolean_byte_limits_as_disabled():
    effective = build_effective_options(
        RapidGlobalOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=1024,
            upload_fallback_enabled=True,
            upload_fallback_max_bytes=1024,
        ),
        RapidBatchOptions(
            allow_hybrid_hash=True,
            allow_upload_fallback=True,
            hybrid_max_bytes=True,
            upload_fallback_max_bytes=True,
        ),
    )

    assert effective.hybrid_max_bytes == 0
    assert effective.upload_fallback_max_bytes == 0


def test_effective_options_treat_noninteger_global_byte_limits_as_disabled():
    effective = build_effective_options(
        RapidGlobalOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes="1024",
            upload_fallback_enabled=True,
            upload_fallback_max_bytes="1024",
        ),
        RapidBatchOptions(allow_hybrid_hash=True, allow_upload_fallback=True),
    )

    assert effective.hybrid_max_bytes == 0
    assert effective.upload_fallback_max_bytes == 0


def test_effective_options_treat_noninteger_request_byte_limits_as_disabled():
    effective = build_effective_options(
        RapidGlobalOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=1024,
            upload_fallback_enabled=True,
            upload_fallback_max_bytes=1024,
        ),
        RapidBatchOptions(
            allow_hybrid_hash=True,
            allow_upload_fallback=True,
            hybrid_max_bytes="1024",
            upload_fallback_max_bytes="1024",
        ),
    )

    assert effective.hybrid_max_bytes == 0
    assert effective.upload_fallback_max_bytes == 0


def test_effective_options_treat_boolean_global_batch_concurrency_as_default():
    effective = build_effective_options(
        RapidGlobalOptions(batch_max_concurrency=True),
        RapidBatchOptions(),
    )

    assert effective.concurrency == 2


def test_effective_options_treat_boolean_request_batch_concurrency_as_default():
    effective = build_effective_options(
        RapidGlobalOptions(batch_max_concurrency=4),
        RapidBatchOptions(concurrency=True),
    )

    assert effective.concurrency == 2


def test_effective_options_treat_noninteger_request_batch_concurrency_as_default():
    effective = build_effective_options(
        RapidGlobalOptions(batch_max_concurrency=4),
        RapidBatchOptions(concurrency="4"),
    )

    assert effective.concurrency == 2


def test_effective_options_treat_noninteger_global_batch_concurrency_as_default():
    effective = build_effective_options(
        RapidGlobalOptions(batch_max_concurrency="1"),
        RapidBatchOptions(),
    )

    assert effective.concurrency == 2


def test_effective_options_treat_string_false_recursive_as_false():
    effective = build_effective_options(
        RapidGlobalOptions(),
        RapidBatchOptions(recursive="false"),
    )

    assert effective.recursive is False


def test_effective_options_treat_request_string_false_feature_flags_as_disabled():
    effective = build_effective_options(
        RapidGlobalOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=1024,
            upload_fallback_enabled=True,
            upload_fallback_max_bytes=1024,
        ),
        RapidBatchOptions(allow_hybrid_hash="false", allow_upload_fallback="false"),
    )

    assert effective.allow_hybrid_hash is False
    assert effective.allow_upload_fallback is False


def test_effective_options_treat_global_string_false_feature_flags_as_disabled():
    effective = build_effective_options(
        RapidGlobalOptions(
            allow_hybrid_hash="false",
            hybrid_max_bytes=1024,
            upload_fallback_enabled="false",
            upload_fallback_max_bytes=1024,
        ),
        RapidBatchOptions(allow_hybrid_hash=True, allow_upload_fallback=True),
    )

    assert effective.allow_hybrid_hash is False
    assert effective.allow_upload_fallback is False


def test_redact_sensitive_text_removes_tokens_cookies_and_links():
    raw = "Cookie=UID=abc; Bearer secret-token https://download.example/file?token=secret openlist-token"
    redacted = redact_sensitive_text(raw, extra_secrets=("openlist-token",))
    assert "secret-token" not in redacted
    assert "openlist-token" not in redacted
    assert "https://download.example" not in redacted
    assert "[REDACTED" in redacted


def test_redact_sensitive_text_removes_json_colon_form_tokens():
    raw = '{"access_token":"SECRETACCESS","refresh_token": "SECRETREFRESH", "token":"SECRETBARE"}'
    redacted = redact_sensitive_text(raw)
    assert "SECRETACCESS" not in redacted
    assert "SECRETREFRESH" not in redacted
    assert "SECRETBARE" not in redacted
    assert "[REDACTED_TOKEN]" in redacted


def test_redact_sensitive_text_removes_json_colon_form_cookie():
    raw = '{"cookie":"UID=abc123"}'
    redacted = redact_sensitive_text(raw)
    assert "UID=abc123" not in redacted


def test_redact_sensitive_text_keeps_non_sensitive_json_fields():
    raw = '{"name":"movie.mkv","size":"12345"}'
    redacted = redact_sensitive_text(raw)
    assert "movie.mkv" in redacted
    assert "12345" in redacted


def test_enabled_hybrid_hash_uses_safe_default_when_global_limit_is_zero() -> None:
    effective = build_effective_options(
        RapidGlobalOptions(allow_hybrid_hash=True, hybrid_max_bytes=0),
        RapidOptions(allow_hybrid_hash=True),
    )

    assert effective.allow_hybrid_hash is True
    assert effective.hybrid_max_bytes == 2 * 1024 * 1024 * 1024
