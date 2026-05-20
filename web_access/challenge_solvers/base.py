from __future__ import annotations

from typing import Any, Protocol


class ChallengeSolver(Protocol):
    name: str

    async def solve(self, ctx: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError
