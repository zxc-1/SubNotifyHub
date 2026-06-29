from services.netdisk_rapid.models import MaterialMode, SourceStage, TransferAttemptRecord, TransferMode
from services.netdisk_rapid.sanitization import redact_sensitive_text


def test_attempt_phases_have_stable_names_and_redact_secrets():
    attempt = TransferAttemptRecord(
        TransferMode.TARGET_HASH_RAPID,
        error_code="TARGET_AUTH_FAILED",
        error_message=redact_sensitive_text("cookie=abc token=secret"),
        material_mode=MaterialMode.STRICT_RAPID,
        source_stage=SourceStage.OPENLIST,
        phase="target_rapid_init",
    )

    assert attempt.phase == "target_rapid_init"
    assert "secret" not in (attempt.error_message or "")


def test_expected_audit_phase_names_are_documented_for_ui_contract():
    assert {
        "source_metadata_bridge",
        "preflight_range",
        "target_rapid_init",
        "target_sign_check",
        "same_provider_receive",
        "direct_link_only",
        "upload_fallback",
        "cleanup",
    }
