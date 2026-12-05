"""Media workflow access to the project's shared TMDB gateway."""

from collections.abc import Awaitable, Mapping
from typing import Any

from domain.media_workflows.errors import MediaWorkflowError
from ports.app_context import get_ctx_optional
from ports.tmdb import TmdbGateway


class TmdbAdapter:
    def __init__(self, gateway: TmdbGateway | None = None) -> None:
        self._gateway = gateway

    def _current(self) -> TmdbGateway:
        context = get_ctx_optional()
        gateway = self._gateway if self._gateway is not None else getattr(context, "tmdb_gateway", None)
        if gateway is None:
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 网关不可用", retryable=True)
        return gateway

    @staticmethod
    async def _result(request: Awaitable[dict | None]) -> dict:
        try:
            result = await request
        except (OSError, TimeoutError):
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 查询失败", retryable=True) from None
        if not isinstance(result, dict):
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 未返回可核验的结果", retryable=True)
        if result.get("success") is False:
            if result.get("status_code") == 34:
                raise MediaWorkflowError("NOT_FOUND", "TMDB 条目不存在")
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 查询失败", retryable=True)
        return result

    async def search(self, media_type: str, title: str, year: int | None) -> list[dict]:
        payload = await self._result(self._current().search(media_type, query=title, year=year))
        rows = payload.get("results")
        if not isinstance(rows, list):
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 搜索结果缺少条目", retryable=True)
        return [self._public(row, media_type) for row in rows[:20] if isinstance(row, Mapping) and type(row.get("id")) is int and row["id"] > 0]

    async def dictionary(self, name: str) -> list[dict]:
        genre_paths = {"movie-genres": "/genre/movie/list", "tv-genres": "/genre/tv/list"}
        if name in genre_paths:
            response = await self._result(self._current().get_json(genre_paths[name]))
            rows = response.get("genres")
            value_key = "id"
        elif name in {"languages", "countries"}:
            try:
                rows = await self._current().configuration_list(name)
            except (OSError, TimeoutError):
                raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 分类字典暂不可用", retryable=True) from None
            value_key = "iso_639_1" if name == "languages" else "iso_3166_1"
        else:
            raise MediaWorkflowError("VALIDATION_ERROR", "未知 TMDB 分类字典")
        if not isinstance(rows, list) or not rows:
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 分类字典缺少有效条目", retryable=True)
        items = []
        seen = set()
        for row in rows:
            value = row.get(value_key) if isinstance(row, Mapping) else None
            valid = (
                type(value) is int and value > 0 if value_key == "id" else isinstance(value, str) and len(value) == 2 and value.isascii() and value.isalpha()
            )
            if not valid or value in seen:
                raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 分类字典条目标识无效", retryable=True)
            label = row.get("name") or row.get("native_name") or row.get("english_name")
            if not isinstance(label, str) or not label.strip():
                raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 分类字典缺少名称", retryable=True)
            seen.add(value)
            items.append({"value": value, "label": label})
        return items

    async def discover(self, collection: str, page: int) -> dict:
        path, fixed_type = {
            "popular-movies": ("/movie/popular", "movie"),
            "popular-tv": ("/tv/popular", "tv"),
            "trending-mixed": ("/trending/all/day", None),
        }[collection]
        payload = await self._result(self._current().get_json(path, params={"page": page}))
        rows, total_pages = payload.get("results"), payload.get("total_pages")
        if not isinstance(rows, list) or payload.get("page") != page or type(total_pages) is not int or total_pages < 0:
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 推荐未返回有效分页", retryable=True)
        items = []
        for row in rows[:20]:
            if not isinstance(row, Mapping) or type(row.get("id")) is not int or row["id"] <= 0:
                continue
            media_type = fixed_type or row.get("media_type")
            if media_type in ("movie", "tv"):
                items.append(self._public(row, media_type))
        return {"items": items, "next_page": page + 1 if page < min(total_pages, 500) else None}

    async def details(self, media_type: str, tmdb_id: int) -> dict:
        payload = await self._result(
            self._current().fetch_detail(media_type, tmdb_id, append_to_response="alternative_titles,translations,keywords"),
        )
        if payload.get("id") != tmdb_id or not (payload.get("title") if media_type == "movie" else payload.get("name")):
            raise MediaWorkflowError("NOT_FOUND", "TMDB 条目与指定类型或 ID 不一致")
        return self._public(payload, media_type)

    async def season(self, tmdb_id: int, season: int) -> dict:
        payload = await self._result(self._current().get_json(f"/tv/{tmdb_id}/season/{season}"))
        if payload.get("season_number") != season or not isinstance(payload.get("episodes"), list):
            raise MediaWorkflowError("UPSTREAM_ERROR", "TMDB 季集结果与请求不一致", retryable=True)
        return {
            "tmdb_id": tmdb_id,
            "season_number": season,
            **({"air_date": payload["air_date"]} if "air_date" in payload else {}),
            "name": payload.get("name"),
            "episodes": [
                {key: row.get(key) for key in ("episode_number", "name", "air_date", "overview")}
                for row in payload["episodes"]
                if isinstance(row, Mapping) and type(row.get("episode_number")) is int
            ],
        }

    @staticmethod
    def _public(payload: Mapping[str, Any], media_type: str) -> dict:
        fields = (
            "id",
            "title",
            "name",
            "original_title",
            "original_name",
            "release_date",
            "first_air_date",
            "genres",
            "genre_ids",
            "keywords",
            "production_countries",
            "origin_country",
            "original_language",
            "overview",
            "poster_path",
            "backdrop_path",
            "vote_average",
            "status",
            "in_production",
            "number_of_episodes",
            "seasons",
            "alternative_titles",
            "translations",
            "aliases",
        )
        return {**{field: payload[field] for field in fields if field in payload}, "media_type": media_type}
