"""Read the account-scoped 115 life list without mutating the event cursor."""

from collections.abc import Mapping
from dataclasses import dataclass
from time import time

from domain.media_workflows.errors import MediaWorkflowError

SYNC_BEHAVIORS = frozenset({1, 2, 5, 6, 14, 18, 20, 22})
type LifeCursor = tuple[int, int]


@dataclass(frozen=True)
class LifeEvent:
    event_time: int
    event_id: int
    behavior_type: int
    file_id: str | None
    parent_id: str | None

    @property
    def cursor(self) -> LifeCursor:
        return self.event_time, self.event_id


def _number(value) -> int:
    if type(value) is int and 0 <= value < 2**63:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        return _number(int(value))
    raise ValueError("invalid 115 life event number")


def _identifier(value) -> str:
    return str(_number(value))


def _collect_events(groups: list, cursor: LifeCursor, events: dict[LifeCursor, LifeEvent]) -> None:
    """Add the events of one life-list page that are newer than the cursor."""
    for group in groups:
        behavior = _number(group["behavior_type"])
        if not isinstance(group["items"], list):
            raise ValueError("invalid event group")
        for row in group["items"]:
            event_time, event_id = _number(row["update_time"]), _number(row["id"])
            if (event_time, event_id) <= cursor:
                continue
            file_id, parent_id = None, None
            if behavior in SYNC_BEHAVIORS:
                file_id = _identifier(row.get("file_id", row.get("fid")))
                parent = row.get("parent_id", row.get("pid"))
                if parent is not None:
                    parent_id = _identifier(parent)
            event = LifeEvent(event_time, event_id, behavior, file_id, parent_id)
            if event.cursor in events and events[event.cursor] != event:
                raise ValueError("conflicting life events")
            events[event.cursor] = event


class Pan115LifeEvents:
    def __init__(self, life_list):
        self.life_list = life_list

    async def __call__(self, binding_id: str, cursor: LifeCursor) -> list[LifeEvent]:
        if self.life_list is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前 115 连接不支持生活事件")
        payload = {"show_type": 0, "start_time": cursor[0], "end_time": int(time())}
        events: dict[LifeCursor, LifeEvent] = {}
        page_markers = set()
        for _ in range(100):
            data = (await self.life_list(binding_id, dict(payload))).get("data")
            try:
                if not isinstance(data, Mapping) or not isinstance(groups := data.get("list"), list):
                    raise ValueError("invalid life list")
                _collect_events(groups, cursor, events)
                marker = data.get("last_data")
                if not groups or marker is None:
                    return sorted(events.values(), key=lambda event: event.cursor)
                if not isinstance(marker, str) or not marker or marker in page_markers:
                    raise ValueError("invalid life list page marker")
                page_markers.add(marker)
                payload["last_data"] = marker
            except (KeyError, ValueError, TypeError, AttributeError):
                raise MediaWorkflowError("UPSTREAM_ERROR", "115 生活事件响应不完整或格式有误", retryable=True) from None
        raise MediaWorkflowError("UPSTREAM_ERROR", "115 生活事件分页未结束", retryable=True)
