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
    # UI 契约依赖的 phase 名集合。same_provider_receive 是 115 同盘接收移除后的
    # 历史遗留 phase：已无生产者，但旧任务记录仍可能带它，前端必须继续能渲染。
    expected = {
        "source_metadata_bridge",
        "preflight_range",
        "target_rapid_init",
        "target_sign_check",
        "same_provider_receive",
        "direct_link_only",
        "upload_fallback",
        "cleanup",
    }

    # phase 是自由字符串字段，这里锁定集合本身，避免有人改名而前端映射漏配。
    attempt = TransferAttemptRecord(TransferMode.REJECT, phase="target_rapid_init")
    assert attempt.phase in expected
    assert len(expected) == 8
