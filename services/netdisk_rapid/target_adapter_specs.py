from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TargetAdapterSpec:
    target_type: str
    required_materials: tuple[str, ...] = ()
    any_of_hashes: tuple[str, ...] = ()
    proof_fields: tuple[str, ...] = ()
    success_markers: tuple[str, ...] = ()
    api_markers: tuple[str, ...] = ()
    semantic: str = "hash_rapid"


class TargetAdapterSpecRegistry:
    def __init__(self, specs: dict[str, TargetAdapterSpec]) -> None:
        self._specs = dict(specs)

    @classmethod
    def default(cls) -> TargetAdapterSpecRegistry:
        return cls(
            {
                "115_normal": TargetAdapterSpec(
                    "115_normal",
                    required_materials=("sha1", "preid", "size", "name", "target_cid"),
                    any_of_hashes=("sha1",),
                    proof_fields=("sign_key", "sign_check", "sign_val"),
                    success_markers=("reuse == true", "status == 2"),
                    api_markers=("https://uplb.115.com/4.0/initupload.php",),
                ),
                "115_open": TargetAdapterSpec(
                    "115_open",
                    required_materials=("sha1", "preid", "size", "name", "target_cid"),
                    any_of_hashes=("sha1",),
                    proof_fields=("sign_key", "sign_check", "sign_val"),
                    success_markers=("reuse == true", "status == 2"),
                    api_markers=("https://proapi.115.com/open/upload/init",),
                ),
                "123": TargetAdapterSpec(
                    "123",
                    any_of_hashes=("md5", "sha1"),
                    success_markers=("Reuse == true", "Key == empty"),
                    api_markers=("/upload/v2/file/sha1_reuse", "create reuse"),
                ),
                "guangya": TargetAdapterSpec(
                    "guangya",
                    any_of_hashes=("md5", "gcid"),
                    success_markers=("code == 156", "check_can_flash_upload == true"),
                    api_markers=("get_res_center_token", "check_can_flash_upload"),
                ),
                "aliyun": TargetAdapterSpec(
                    "aliyun",
                    required_materials=("pre_hash", "content_hash", "size", "name"),
                    any_of_hashes=("sha1",),
                    proof_fields=("proof_version", "proof_code"),
                    success_markers=("rapid_upload == true", "PreHashMatched"),
                    api_markers=("createWithFolders", "/adrive/v1.0/openFile/create"),
                ),
                "baidu": TargetAdapterSpec(
                    "baidu",
                    required_materials=("content_md5", "slice_md5", "content_crc32", "size", "path"),
                    any_of_hashes=("md5",),
                    success_markers=("return_type == 2", "rapidupload success"),
                    api_markers=("method=rapidupload", "method=precreate"),
                ),
                "quark": TargetAdapterSpec(
                    "quark",
                    required_materials=("md5", "sha1", "size", "name"),
                    any_of_hashes=("md5", "sha1"),
                    proof_fields=("task_id", "proof_seed1", "proof_seed2", "proof_code1", "proof_code2"),
                    success_markers=("finish == true", "Finish == true"),
                    api_markers=("/file/upload/pre", "/file/update/hash"),
                ),
                "uc": TargetAdapterSpec(
                    "uc",
                    required_materials=("md5", "sha1", "size", "name"),
                    any_of_hashes=("md5", "sha1"),
                    proof_fields=("task_id", "proof_seed1", "proof_seed2", "proof_code1", "proof_code2"),
                    success_markers=("finish == true", "Finish == true"),
                    api_markers=("/file/upload/pre", "/file/update/hash"),
                ),
                "189": TargetAdapterSpec(
                    "189",
                    required_materials=("md5", "size", "name", "target_path"),
                    any_of_hashes=("md5",),
                    success_markers=("FileDataExists == 1",),
                    api_markers=("OldUploadCreate", "OldUploadCommit"),
                ),
                "pikpak": TargetAdapterSpec(
                    "pikpak",
                    required_materials=("sha1", "size", "name"),
                    any_of_hashes=("sha1",),
                    success_markers=("Resumable == nil",),
                    api_markers=("create file hash", "UPLOAD_TYPE_RESUMABLE"),
                ),
                "cd2_copy": TargetAdapterSpec(
                    "cd2_copy",
                    api_markers=("CloudDrive2 gRPC CopyFileRequest",),
                    semantic="metadata_copy",
                ),
                "direct_link": TargetAdapterSpec(
                    "direct_link",
                    api_markers=("302", "GetDirectUrl", "StreamByPickcode"),
                    semantic="direct_link_only",
                ),
            }
        )

    def get(self, target_type: str) -> TargetAdapterSpec:
        key = str(target_type or "").strip()
        try:
            return self._specs[key]
        except KeyError as exc:
            raise KeyError(f"unknown target adapter spec: {key}") from exc

    def required_materials(self, target_type: str) -> tuple[str, ...]:
        return self.get(target_type).required_materials

    def proof_fields(self, target_type: str) -> tuple[str, ...]:
        return self.get(target_type).proof_fields
