from __future__ import annotations

from services.netdisk_rapid.models import SourceStage, TransferTaskRecord


class InMemoryNetdiskRapidStore:
    def __init__(self) -> None:
        self._tasks: dict[str, TransferTaskRecord] = {}
        self._materials: dict[tuple[str, int, str], dict[str, object]] = {}
        self._probe_failures: dict[tuple[str, str], str] = {}
        self._proofs: dict[tuple[str, int, str], str] = {}
        self._links: dict[str, dict[str, object]] = {}

    def save_task(self, record: TransferTaskRecord) -> None:
        self._tasks[record.task_id] = record

    def get_task(self, task_id: str) -> TransferTaskRecord | None:
        return self._tasks.get(task_id)

    def list_tasks(self) -> tuple[TransferTaskRecord, ...]:
        return tuple(self._tasks.values())

    def save_material(
        self,
        source_identity: str,
        size: int,
        marker: str,
        *,
        full_sha1: str,
        preid: str,
        source_stage: SourceStage,
    ) -> None:
        self._materials[(source_identity, size, marker)] = {
            "full_sha1": full_sha1,
            "preid": preid,
            "source_stage": source_stage,
        }

    def get_material(self, source_identity: str, size: int, marker: str) -> dict[str, object] | None:
        return self._materials.get((source_identity, size, marker))

    def save_probe_failure(self, provider: str, share_id: str, error_code: str) -> None:
        self._probe_failures[(provider, share_id)] = error_code

    def get_probe_failure(self, provider: str, share_id: str) -> str | None:
        return self._probe_failures.get((provider, share_id))

    def save_proof(self, full_sha1: str, size: int, sign_check: str, sign_val: str) -> None:
        self._proofs[(full_sha1.upper(), size, sign_check)] = sign_val

    def get_proof(self, full_sha1: str, size: int, sign_check: str) -> str | None:
        return self._proofs.get((full_sha1.upper(), size, sign_check))

    def save_link(self, source_identity: str, url: str, headers: dict[str, str]) -> None:
        self._links[source_identity] = {"url": url, "headers": dict(headers)}

    def get_link(self, source_identity: str) -> dict[str, object] | None:
        return self._links.get(source_identity)
