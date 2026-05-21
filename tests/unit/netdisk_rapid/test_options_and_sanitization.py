from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions, build_effective_options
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


def test_redact_sensitive_text_removes_tokens_cookies_and_links():
    raw = "Cookie=UID=abc; Bearer secret-token https://download.example/file?token=secret openlist-token"
    redacted = redact_sensitive_text(raw, extra_secrets=("openlist-token",))
    assert "secret-token" not in redacted
    assert "openlist-token" not in redacted
    assert "https://download.example" not in redacted
    assert "[REDACTED" in redacted
