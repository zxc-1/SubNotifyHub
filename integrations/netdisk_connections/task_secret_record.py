from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class EncryptedTaskSecretRecord:
    secret_ref: str
    owner_type: Literal["task", "batch"]
    owner_id: str
    provider_id: str
    envelope_version: int
    key_id: str
    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)
    tag: bytes = field(repr=False)
    expires_at: datetime
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.owner_type not in ("task", "batch"):
            raise ValueError("owner_type must be task or batch")
        for name in ("secret_ref", "owner_id", "provider_id", "key_id"):
            if not str(getattr(self, name)).strip():
                raise ValueError(f"{name} cannot be empty")
