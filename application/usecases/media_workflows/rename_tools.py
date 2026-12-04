"""Generate media filenames and persist successful, idempotent operations."""

import re
from pathlib import PurePosixPath

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.parser import parse_media_name
from services.media_workflows.library.rename_templates import PRESETS, render_filename

_ENABLED = {"tv_simple", "tv_detailed", "movie_imdb", "movie_detailed", "movie_simple"}
VARIABLES = (
    "title",
    "year",
    "season",
    "episode",
    "quality",
    "hdr",
    "source",
    "codec",
    "format",
    "audio",
    "audio_codec",
    "language",
    "subtitle",
    "group",
    "extension",
    "month",
    "day",
    "episode_title",
    "num:N",
)


def template_reference(saved=(), *, enabled_only=False):
    items = {name: {"name": name, "type": "preset", "enabled": name in _ENABLED, "template": template} for name, template in PRESETS.items()}
    for item in saved:
        items[item.template_id] = {
            "name": item.template_id,
            "type": "preset" if item.template_id in PRESETS else "custom",
            "enabled": item.enabled,
            "template": item.file_template,
            "description": item.description,
            "display_name": item.name,
            "active": item.active,
            "media_type": item.media_type,
        }
    return {
        "items": [item for item in items.values() if not enabled_only or item["enabled"]],
        "variables": list(VARIABLES),
    }


def generate_names(body, saved=()):
    templates = {item["name"]: item for item in template_reference(saved)["items"]}
    if body.custom_template is None and body.template_name and body.template_name not in templates:
        raise MediaWorkflowError("NOT_FOUND", "重命名模板不存在")
    if body.custom_template is None and body.template_name and not templates[body.template_name]["enabled"]:
        raise MediaWorkflowError("VALIDATION_ERROR", "重命名模板已停用")
    items = []
    for original in body.filenames:
        path = PurePosixPath(original)
        parsed = parse_media_name(original)
        pair = parsed.season_episodes[0] if parsed.season_episodes else (None, None)
        title = body.custom_title or parsed.title or path.stem
        quality = parsed.quality
        metadata = body.metadata.model_dump(exclude_none=True) if body.metadata else {}
        season = metadata.get("season", pair[0])
        episode = metadata.get("episode", pair[1])
        media_type = metadata.get("media_type") or ("tv" if season is not None else "movie")
        date = re.search(r"(?<!\d)((?:19|20)\d{2})[.\-]?(0[1-9]|1[0-2])[.\-]?([0-2]\d|3[01])(?!\d)", path.stem)
        values = {
            "title": title,
            "year": parsed.year,
            "season": season if season is not None else 1,
            "episode": episode or 1,
            "quality": quality.get("resolution"),
            "hdr": quality.get("hdr"),
            "source": quality.get("release_source"),
            "codec": quality.get("video_codec"),
            "format": quality.get("video_codec"),
            "audio": quality.get("audio_codec"),
            "audio_codec": quality.get("audio_codec"),
            "language": None,
            "subtitle": None,
            "group": None,
            "episode_title": None,
            "extension": path.suffix or ".mp4",
            "original_name": path.stem,
            "media_type": media_type,
            "resolution": quality.get("resolution"),
            "video_codec": quality.get("video_codec"),
            "episode_span": f"S{season:02d}E{episode:02d}" if season is not None and episode is not None else "",
            "episode_end": episode,
            "tmdb_id": None,
            "month": int(date[2]) if date else None,
            "day": int(date[3]) if date else None,
            **{key: value for key, value in metadata.items() if key != "media_type"},
        }
        if date and values["year"] is None:
            values["year"] = int(date[1])
        template = body.custom_template or templates[body.template_name or ("tv_simple" if media_type == "tv" else "movie_imdb")]["template"]
        try:
            renamed = render_filename(template, values, original)
        except ValueError as exc:
            items.append({"original": original, "status": "failed", "error": str(exc)})
            continue
        items.append(
            {
                "original": original,
                "renamed": renamed,
                "status": "success",
                "media_type": media_type,
                "title": values["title"],
                "season": season,
                "episode": episode,
            }
        )
    successes = sum(row["status"] == "success" for row in items)
    return {"items": items, "success_count": successes, "failed_count": len(items) - successes}


async def record_generation(runtime, body, key, context):
    async def command(tx):
        from services.media_workflows.config import OrganizationConfig

        snapshot = await runtime.config.get(tx=tx)
        generated = generate_names(body, OrganizationConfig.model_validate(snapshot["values"]["organization"]).templates)
        stamp = runtime.jobs.clock() // 1000
        for row in generated["items"]:
            if row["status"] == "success":
                await tx.execute(
                    """INSERT INTO mw_rename_history(owner_key,original,renamed,timestamp,media_type,title,season,episode)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (LIBRARY_OWNER, row["original"], row["renamed"], stamp, row["media_type"], row["title"], row["season"], row["episode"]),
                )
        await tx.execute(
            """DELETE FROM mw_rename_history WHERE owner_key=? AND id <=
            (SELECT id FROM mw_rename_history WHERE owner_key=? ORDER BY id DESC LIMIT 1 OFFSET 1000)""",
            (LIBRARY_OWNER, LIBRARY_OWNER),
        )
        return 200, generated

    return await runtime.requests.execute(context.actor_key, "rename.generate", key, body.model_dump(), command)


async def history(runtime, limit, before):
    async with runtime.db.transaction() as tx:
        total = (await tx.fetchone("SELECT count(*) FROM mw_rename_history WHERE owner_key=?", (LIBRARY_OWNER,)))[0]
        rows = await tx.fetchall(
            """SELECT id,original,renamed,timestamp,media_type,title,season,episode FROM mw_rename_history
             WHERE owner_key=? AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?""",
            (LIBRARY_OWNER, before, before, limit + 1),
        )
    return {"total": total, "items": [dict(row) for row in rows[:limit]], "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None}


async def clear_history(runtime, context, key):
    async def command(tx):
        count = await tx.execute("DELETE FROM mw_rename_history WHERE owner_key=?", (LIBRARY_OWNER,))
        return 200, {"deleted": count}

    return await runtime.requests.execute(context.actor_key, "rename.history.clear", key, {}, command)
