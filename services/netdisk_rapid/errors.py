from __future__ import annotations


class NetdiskRapidError(Exception):
    """Domain error with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")
