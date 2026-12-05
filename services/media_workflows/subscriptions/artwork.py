"""Subscription artwork as TMDB reports it: relative image paths and the release year, checked before they are stored."""

import re

from domain.media_workflows.error_messages import user_message
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db
from services.media_workflows.stores.subscriptions import SubscriptionStore

# TMDB 详情里的 poster_path / backdrop_path 形如 /kqjL17yufvn9OVLyXYpvtyrFfak.jpg；绝对地址、路径穿越和别的值都不认
_IMAGE_PATH = re.compile(r"/[A-Za-z0-9_-]{1,150}\.(?:jpg|jpeg|png|webp|svg)")


def tmdb_image_path(value: object) -> str | None:
    """A TMDB relative image path such as ``/abc.jpg``, or None for anything else."""
    return value if isinstance(value, str) and _IMAGE_PATH.fullmatch(value) else None


def artwork_year(value: object) -> int | None:
    """A plausible release year, or None."""
    return value if type(value) is int and 1800 <= value <= 9999 else None


def artwork(details: dict) -> dict:
    """The poster and backdrop paths of a TMDB details reply."""
    return {"poster_path": tmdb_image_path(details.get("poster_path")), "backdrop_path": tmdb_image_path(details.get("backdrop_path"))}


def release_year(details: dict) -> int | None:
    """The year of first_air_date or release_date, read the same way as the run's metadata step."""
    source = details.get("first_air_date") or details.get("release_date")
    return artwork_year(int(source[:4])) if isinstance(source, str) and source[:4].isdigit() else None


async def backfill_artwork(db: Db, tmdb, *, refresh: bool = False) -> dict:
    """Fill artwork from TMDB details for subscriptions that have none yet (every subscription with refresh).

    A subscription TMDB cannot answer for is reported in failed and the rest still run; revisions do not change.
    """
    rows = await db.fetchall(
        """SELECT subscription_id,media_type,tmdb_id FROM mw_subscriptions
           WHERE ? OR (poster_path IS NULL AND backdrop_path IS NULL AND year IS NULL) ORDER BY subscription_id""",
        (int(refresh),),
    )
    store, filled, failed = SubscriptionStore(db), 0, []
    for row in rows:
        try:
            details = await tmdb.details(row["media_type"], row["tmdb_id"])
        except MediaWorkflowError as exc:
            failed.append({"subscription_id": row["subscription_id"], "code": exc.code, "message": user_message(exc.code, exc.message)})
            continue
        found = {**artwork(details), "year": release_year(details)}
        async with db.transaction() as tx:
            await store.record_artwork_in(tx, row["subscription_id"], **found)
        filled += any(value is not None for value in found.values())
    return {"checked": len(rows), "filled": filled, "failed": failed}
