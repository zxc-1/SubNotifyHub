from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from tg_bot.common.outmsg import TgOutMessage

from .offline_submit_dedup import DedupResult


@dataclass(slots=True)
class Cloud115OfflineCommand:
    chat_id: int
    urls: List[str]
    wp_path_id_override: Optional[int] = None
    user_id: int = 0


@dataclass(slots=True)
class Cloud115OfflineSubmitResult:
    messages: list[TgOutMessage]
    error_code: str | None
    terminal: bool = True


@dataclass(slots=True)
class Cloud115DedupEvent:
    url: str
    pre: str
    cnt: int
    key: str
    token: str = ""


@dataclass(slots=True)
class Cloud115OfflineState:
    label: str
    cookie: str = ""
    poll_on_submit: bool = False
    dup_persistent: bool = False
    dup_window_min: int = 0
    wp_path_id: Optional[int] = None
    dedup_result: Optional[DedupResult] = None
    succeeded: List[Dict[str, str]] = field(default_factory=list)
    failed: List[Tuple[str, str]] = field(default_factory=list)
    confirm_msg: str = ""


@dataclass(slots=True)
class Cloud115QrCallbackContext:
    qid: str
    data: str
    chat_id: int
    message_id: int
    user_id: int


@dataclass(slots=True)
class Cloud115OffdirContext:
    qid: str
    data: str
    chat_id: int
    message_id: int
    user_id: int


@dataclass(slots=True)
class Cloud115DupCallbackContext:
    qid: str
    data: str
    chat_id: int
    message_id: int
    user_id: int


@dataclass(slots=True)
class Cloud115DirCallbackContext:
    qid: str
    data: str
    chat_id: int
    message_id: int
    user_id: int
