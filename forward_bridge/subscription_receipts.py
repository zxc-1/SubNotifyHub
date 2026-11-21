"""Durable creation intents and short confirmed receipts (no remote params)."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from .subscription_coordination import coordination_root
from .subscription_identity import SubscriptionStateUnavailable, subscription_identity

RECEIPT_SECONDS = 30


def _state_path(media_type: str, tmdb_id: int) -> Path:
    kind, number = subscription_identity(media_type, tmdb_id)
    return coordination_root() / f"{kind}-{number}.json"


def load_state(media_type: str, tmdb_id: int) -> dict | None:
    path = _state_path(media_type, tmdb_id)
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        kind, number = subscription_identity(media_type, tmdb_id)
        if (
            not isinstance(state, dict)
            or state.get("media_type") != kind
            or state.get("tmdb_id") != number
            or state.get("state") not in {"uncertain", "confirmed"}
        ):
            raise ValueError("invalid receipt identity/state")
        return state
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError) as exc:
        raise SubscriptionStateUnavailable(f"state_unavailable: receipt read {type(exc).__name__}") from exc


def _write_state(media_type: str, tmdb_id: int, state: dict) -> None:
    path = _state_path(media_type, tmdb_id)
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except (OSError, ValueError, TypeError) as exc:
        raise SubscriptionStateUnavailable(f"state_unavailable: receipt write {type(exc).__name__}") from exc
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def begin_create(media_type: str, tmdb_id: int) -> None:
    kind, number = subscription_identity(media_type, tmdb_id)
    _write_state(kind, number, {"media_type": kind, "tmdb_id": number, "state": "uncertain", "time": time.time()})


def confirm_subscription(media_type: str, tmdb_id: int, uuid: str, seasons: list[int]) -> None:
    kind, number = subscription_identity(media_type, tmdb_id)
    if not isinstance(uuid, str) or not uuid.strip():
        raise SubscriptionStateUnavailable("state_unavailable: confirmation UUID missing")
    _write_state(
        kind,
        number,
        {
            "media_type": kind,
            "tmdb_id": number,
            "state": "confirmed",
            "uuid": uuid,
            "selected_seasons": list(seasons),
            "time": time.time(),
        },
    )


def receipt_entry(state: dict | None) -> dict | None:
    if not state or state.get("state") != "confirmed":
        return None
    try:
        age = time.time() - float(state["time"])
        uuid = state["uuid"]
        seasons = state["selected_seasons"]
        if not isinstance(uuid, str) or not uuid or not isinstance(seasons, list):
            raise ValueError("invalid confirmed receipt")
        if not 0 <= age <= RECEIPT_SECONDS:
            return None
        return {**state, "receipt_only": True, "name": "", "raw": {}}
    except (KeyError, ValueError, TypeError) as exc:
        raise SubscriptionStateUnavailable("state_unavailable: invalid confirmed receipt") from exc


def clear_state(media_type: str, tmdb_id: int) -> None:
    try:
        _state_path(media_type, tmdb_id).unlink(missing_ok=True)
    except OSError as exc:
        raise SubscriptionStateUnavailable("state_unavailable: receipt delete failed") from exc
