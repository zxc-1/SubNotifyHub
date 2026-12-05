"""Normalize the persisted episode scope shared by search and inventory."""

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, ValidationError

from domain.media_workflows.errors import MediaWorkflowError


class _Range(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    min_episode: PositiveInt | None = None
    max_episode: PositiveInt | None = None
    exclude_episodes: list[PositiveInt] = Field(default_factory=list, max_length=5000)


class _Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: str = "all"
    seasons: list[NonNegativeInt] = Field(default_factory=list, max_length=500)
    include_specials: bool = False
    episode_ranges: dict[str, _Range] = Field(default_factory=dict)


def normalize_selection(media_type: str, selection: dict) -> dict:
    try:
        spec = _Selection.model_validate(selection)
        if spec.mode not in {"all", "explicit"} or media_type not in {"tv", "movie"}:
            raise ValueError
        if media_type == "movie":
            if spec.episode_ranges:
                raise ValueError
            return {"mode": "all", "seasons": [], "include_specials": False}
        explicit = spec.mode == "explicit"
        seasons = sorted(set(spec.seasons)) if explicit else []
        if explicit and not seasons:
            raise ValueError
        result = {"mode": spec.mode, "seasons": seasons, "include_specials": 0 in seasons if explicit else spec.include_specials}
        ranges = {}
        for key, bounds in spec.episode_ranges.items():
            if not key.isascii() or not key.isdigit() or len(key) > 8 or str(int(key)) != key or explicit and int(key) not in seasons:
                raise ValueError
            minimum, maximum = bounds.min_episode, bounds.max_episode
            if minimum is not None and maximum is not None and maximum < minimum:
                raise ValueError
            ranges[key] = {
                "min_episode": minimum,
                "max_episode": maximum,
                "exclude_episodes": sorted(set(bounds.exclude_episodes)),
            }
        if ranges:
            result["episode_ranges"] = ranges
        return result
    except (ValidationError, ValueError):
        raise MediaWorkflowError("VALIDATION_ERROR", "invalid subscription season or episode scope") from None


def merge_selection(media_type: str, original: dict, additional: dict) -> dict:
    if media_type == "movie":
        return original
    explicit = original["mode"] == additional["mode"] == "explicit"
    return normalize_selection(
        media_type,
        {
            "mode": "explicit" if explicit else "all",
            "seasons": sorted(set(original["seasons"]) | set(additional["seasons"])) if explicit else [],
            "include_specials": original["include_specials"] or additional["include_specials"],
            "episode_ranges": {**additional.get("episode_ranges", {}), **original.get("episode_ranges", {})},
        },
    )
