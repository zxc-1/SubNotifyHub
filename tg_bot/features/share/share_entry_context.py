from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True, frozen=True)
class ShareEntryContext:
    chat_id: int
    user_id: int
    share_url: str
    hint_text: str | None = None
    hint_text_raw: str | None = None
    season_hint: int | None = None
    edit_message_id: int | None = None


@dataclass(slots=True, frozen=True)
class ShareEntryTrace:
    route_name: str = "share_entry"
    submit_owner: str = "share_submit_workflow"
    fallback_reply_code: str | None = None

    @property
    def steps(self) -> list[str]:
        steps = ["route", "submit"]
        if self.fallback_reply_code:
            steps.append("fallback")
        return steps

    def as_dict(self) -> dict[str, Any]:
        return {
            "route": self.route_name,
            "submit_owner": self.submit_owner,
            "fallback_reply_code": self.fallback_reply_code,
            "steps": self.steps,
        }
