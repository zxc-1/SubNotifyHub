from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions, build_effective_batch_options
from services.netdisk_rapid.sanitization import redact_sensitive_text


def test_effective_batch_options_clamp_request_concurrency() -> None:
    effective = build_effective_batch_options(
        RapidGlobalOptions(batch_max_concurrency=4),
        RapidBatchOptions(recursive=True, concurrency=99),
    )

    assert effective.recursive is True
    assert effective.concurrency == 4


def test_effective_batch_options_default_invalid_concurrency() -> None:
    assert build_effective_batch_options(RapidGlobalOptions(batch_max_concurrency=True), RapidBatchOptions()).concurrency == 2
    assert build_effective_batch_options(RapidGlobalOptions(batch_max_concurrency=4), RapidBatchOptions(concurrency=True)).concurrency == 2
    assert build_effective_batch_options(RapidGlobalOptions(batch_max_concurrency="1"), RapidBatchOptions()).concurrency == 2  # type: ignore[arg-type]


def test_effective_batch_options_treat_string_false_recursive_as_false() -> None:
    effective = build_effective_batch_options(
        RapidGlobalOptions(),
        RapidBatchOptions(recursive="false"),  # type: ignore[arg-type]
    )

    assert effective.recursive is False


def test_redact_sensitive_text_removes_tokens_cookies_and_links() -> None:
    raw = "Cookie=UID=abc; Bearer secret-token https://download.example/file?token=secret openlist-token"
    redacted = redact_sensitive_text(raw, extra_secrets=("openlist-token",))
    assert "secret-token" not in redacted
    assert "openlist-token" not in redacted
    assert "https://download.example" not in redacted
    assert "[REDACTED" in redacted


def test_redact_sensitive_text_removes_json_colon_form_tokens() -> None:
    raw = '{"access_token":"SECRETACCESS","refresh_token": "SECRETREFRESH", "token":"SECRETBARE"}'
    redacted = redact_sensitive_text(raw)
    assert "SECRETACCESS" not in redacted
    assert "SECRETREFRESH" not in redacted
    assert "SECRETBARE" not in redacted
    assert "[REDACTED_TOKEN]" in redacted


def test_redact_sensitive_text_removes_json_colon_form_cookie() -> None:
    raw = '{"cookie":"UID=abc123"}'
    redacted = redact_sensitive_text(raw)
    assert "UID=abc123" not in redacted


def test_redact_sensitive_text_keeps_non_sensitive_json_fields() -> None:
    raw = '{"name":"movie.mkv","size":"12345"}'
    redacted = redact_sensitive_text(raw)
    assert "movie.mkv" in redacted
    assert "12345" in redacted
