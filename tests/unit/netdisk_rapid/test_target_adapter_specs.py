from services.netdisk_rapid.target_adapter_specs import TargetAdapterSpecRegistry


def test_115_spec_requires_sha1_preid_and_optional_sign_check():
    spec = TargetAdapterSpecRegistry.default().get("115_normal")

    assert spec.required_materials == ("sha1", "preid", "size", "name", "target_cid")
    assert spec.proof_fields == ("sign_key", "sign_check", "sign_val")
    assert spec.success_markers == ("reuse == true", "status == 2")


def test_123_spec_accepts_md5_or_sha1_reuse():
    spec = TargetAdapterSpecRegistry.default().get("123")

    assert spec.any_of_hashes == ("md5", "sha1")
    assert "Reuse == true" in spec.success_markers
    assert "/upload/v2/file/sha1_reuse" in spec.api_markers


def test_guangya_spec_accepts_md5_or_gcid():
    spec = TargetAdapterSpecRegistry.default().get("guangya")

    assert spec.any_of_hashes == ("md5", "gcid")
    assert "code == 156" in spec.success_markers
    assert "check_can_flash_upload" in spec.api_markers


def test_aliyun_spec_records_pre_hash_content_hash_and_proof_code():
    spec = TargetAdapterSpecRegistry.default().get("aliyun")

    assert spec.required_materials == ("pre_hash", "content_hash", "size", "name")
    assert spec.proof_fields == ("proof_version", "proof_code")
    assert "rapid_upload == true" in spec.success_markers


def test_baidu_spec_records_md5_slice_crc32():
    spec = TargetAdapterSpecRegistry.default().get("baidu")

    assert spec.required_materials == ("content_md5", "slice_md5", "content_crc32", "size", "path")
    assert "return_type == 2" in spec.success_markers


def test_quark_uc_spec_records_hash_update_and_proof():
    for target in ("quark", "uc"):
        spec = TargetAdapterSpecRegistry.default().get(target)
        assert spec.required_materials == ("md5", "sha1", "size", "name")
        assert "task_id" in spec.proof_fields
        assert "finish == true" in spec.success_markers


def test_189_and_pikpak_specs_are_distinct():
    registry = TargetAdapterSpecRegistry.default()

    assert registry.get("189").required_materials == ("md5", "size", "name", "target_path")
    assert "FileDataExists == 1" in registry.get("189").success_markers
    assert registry.get("pikpak").required_materials == ("sha1", "size", "name")
    assert "Resumable == nil" in registry.get("pikpak").success_markers
