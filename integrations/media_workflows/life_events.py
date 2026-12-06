"""Read the account-scoped 115 life list without mutating the event cursor."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from time import time

from domain.media_workflows.errors import MediaWorkflowError

# 115 names the event type of a life-list group, for example "move_file"; these are its numbers (p115client BEHAVIOR_NAME_TO_TYPE).
BEHAVIOR_TYPES = {
    "upload_image_file": 1,
    "upload_file": 2,
    "star_image": 3,
    "star_file": 4,
    "move_image_file": 5,
    "move_file": 6,
    "browse_image": 7,
    "browse_video": 8,
    "browse_audio": 9,
    "browse_document": 10,
    "receive_files": 14,
    "new_folder": 17,
    "copy_folder": 18,
    "folder_label": 19,
    "folder_rename": 20,
    "delete_file": 22,
    "copy_file": 23,
    "file_rename": 24,
}
_BEHAVIOR_NAMES = {number: name for name, number in BEHAVIOR_TYPES.items()}
SYNC_BEHAVIORS = frozenset({1, 2, 5, 6, 14, 18, 20, 22})
_MAX_PAGES = 100
type LifeCursor = tuple[int, int]
type LifeRequest = Callable[[str, dict], Awaitable[dict]]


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


def _behavior(value) -> int | None:
    """The event type of a life-list group; None for a type that is not a file operation, such as publishing a record."""
    if isinstance(value, str) and not (value.isascii() and value.isdecimal()):
        return BEHAVIOR_TYPES.get(value)
    return _number(value)


def _add_rows(rows: list, behavior: int, cursor: LifeCursor, events: dict[LifeCursor, LifeEvent], *, until: int | None = None) -> bool:
    """Add the rows newer than the cursor; return whether a row older than the cursor was reached."""
    older = False
    for row in rows:
        event_time, event_id = _number(row["update_time"]), _number(row["id"])
        older |= event_time < cursor[0]
        # A row newer than this poll is read by the next poll, after the groups listed up to then.
        if (event_time, event_id) <= cursor or until is not None and event_time > until:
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
    return older


def _collect_events(groups: list, cursor: LifeCursor, events: dict[LifeCursor, LifeEvent]) -> list[tuple[int, str]]:
    """Add the events of one life-list page newer than the cursor; return (type, date) of synced groups listed only in part."""
    partial = []
    for group in groups:
        if "items" not in group:
            # An entry without items, such as a login, is not a file operation.
            _number(group["update_time"])
            continue
        behavior = _behavior(group["behavior_type"])
        items = group["items"]
        if not isinstance(items, list):
            raise ValueError("invalid event group")
        if behavior is None:
            continue
        _add_rows(items, behavior, cursor, events)
        if behavior in SYNC_BEHAVIORS and _number(group.get("total", len(items))) > len(items):
            if not isinstance(date := group["date"], str) or not date:
                raise ValueError("invalid event group date")
            partial.append((behavior, date))
    return partial


class Pan115LifeEvents:
    def __init__(self, life_list: LifeRequest | None, behavior_detail: LifeRequest | None = None, *, detail_page_size: int = 32):
        self.life_list = life_list
        self.behavior_detail = behavior_detail
        self.detail_page_size = detail_page_size

    async def __call__(self, binding_id: str, cursor: LifeCursor) -> list[LifeEvent]:
        if self.life_list is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前 115 连接不支持生活事件")
        payload = {"show_type": 0, "start_time": cursor[0], "end_time": int(time())}
        events: dict[LifeCursor, LifeEvent] = {}
        partial = await self._list(binding_id, payload, cursor, events)
        try:
            for behavior, date in dict.fromkeys(partial):
                await self._rest_of_group(binding_id, behavior, date, cursor, payload["end_time"], events)
        except (KeyError, ValueError, TypeError, AttributeError):
            raise MediaWorkflowError("UPSTREAM_ERROR", "115 生活事件明细不完整或格式有误", retryable=True) from None
        return sorted(events.values(), key=lambda event: event.cursor)

    async def _list(self, binding_id: str, payload: dict, cursor: LifeCursor, events: dict) -> list[tuple[int, str]]:
        partial: list[tuple[int, str]] = []
        page_markers = set()
        for _ in range(_MAX_PAGES):
            data = (await self.life_list(binding_id, dict(payload))).get("data")
            try:
                if not isinstance(data, Mapping) or not isinstance(groups := data.get("list"), list):
                    raise ValueError("invalid life list")
                partial.extend(_collect_events(groups, cursor, events))
                marker = data.get("last_data")
                if not groups or marker is None:
                    return partial
                if not isinstance(marker, str) or not marker or marker in page_markers:
                    raise ValueError("invalid life list page marker")
                page_markers.add(marker)
                payload["last_data"] = marker
            except (KeyError, ValueError, TypeError, AttributeError):
                raise MediaWorkflowError("UPSTREAM_ERROR", "115 生活事件响应不完整或格式有误", retryable=True) from None
        raise MediaWorkflowError("UPSTREAM_ERROR", "115 生活事件分页未结束", retryable=True)

    async def _rest_of_group(self, binding_id: str, behavior: int, date: str, cursor: LifeCursor, end_time: int, events: dict) -> None:
        """115 lists only the first events of a large group; read the rest from its behavior detail, newest first."""
        if self.behavior_detail is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前 115 连接读不到生活事件明细")
        request = {"type": _BEHAVIOR_NAMES[behavior], "date": date, "limit": self.detail_page_size, "offset": 0}
        for _ in range(_MAX_PAGES):
            data = (await self.behavior_detail(binding_id, dict(request))).get("data")
            if not isinstance(data, Mapping) or not isinstance(rows := data.get("list"), list):
                raise ValueError("invalid life behavior detail")
            if _add_rows(rows, behavior, cursor, events, until=end_time) or not rows or not data["next_page"]:
                return
            request["offset"] += self.detail_page_size
        raise MediaWorkflowError("UPSTREAM_ERROR", "115 生活事件明细分页未结束", retryable=True)
