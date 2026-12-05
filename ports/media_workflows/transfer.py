"""Submission and reconciliation of a single share-file transfer."""

from typing import Protocol

from domain.media_workflows.acquisition import TransferReceipt, TransferRequest


class TransferPort(Protocol):
    async def ensure_submitted(self, request: TransferRequest) -> TransferReceipt: ...

    async def reconcile(self, operation_key: str) -> TransferReceipt: ...

    async def request_cancel(self, operation_key: str) -> TransferReceipt: ...
