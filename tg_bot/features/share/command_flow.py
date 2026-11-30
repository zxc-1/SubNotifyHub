from __future__ import annotations

import asyncio
from importlib import import_module
from types import ModuleType
from typing import Any


def _share_url_module() -> ModuleType:
    return import_module("domain.share115.url")


def _storage_schema_module() -> ModuleType:
    return import_module("tg_bot.storage.schema")


def _share_map_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.share_map")


def _tg_bot_api_module() -> ModuleType:
    return import_module("ports.tg_bot_api")


def _title_series_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.title_series")


def _delete_title_mappings_by_tmdb_id(tmdb_id: int) -> int:
    return int(_title_series_module().delete_title_mappings_by_tmdb_id(int(tmdb_id)) or 0)


def _delete_series_mappings_by_tmdb_id(tmdb_id: int) -> int:
    return int(_title_series_module().delete_series_mappings_by_tmdb_id(int(tmdb_id)) or 0)


def _parse_command_parts(command_name: str, args: Any, *, logger: Any) -> list[str]:
    if isinstance(args, str):
        return [x for x in args.split() if x]
    try:
        return list(args or [])
    except (TypeError, ValueError) as exc:
        logger.detail(
            f"ℹ️ [命令处理]参数解析失败：无法将 /{command_name} 命令参数转换为列表。"
            "可能原因：参数类型不支持迭代、数据结构异常、或参数为 None。"
            "影响：使用空参数列表继续处理,用户会看到用法提示",
            args=str(args),
            error=type(exc).__name__,
        )
        return []


def _resolve_share_code(raw: str) -> str:
    share_code, _receive_code = _share_url_module().parse_share_url(raw)
    return (share_code or raw or "").strip()


def _format_mapping_message(row: dict[str, Any]) -> str:
    season = row.get("season")
    season_s = f"S{int(season):02d}" if season is not None else "-"
    return (
        "🧷 绑定信息\n"
        f"- share_code：{row.get('share_code')}\n"
        f"- 提取码：{row.get('receive_code') or '-'}\n"
        f"- tmdb_id：{row.get('tmdb_id')}\n"
        f"- 类型：{row.get('media_type')}\n"
        f"- 标题：{row.get('title') or '-'}\n"
        f"- 年份：{row.get('year') or '-'}\n"
        f"- 季：{season_s}"
    )


async def run_map_command(chat_id: int, args: Any, *, logger: Any) -> None:
    tg_api = _tg_bot_api_module()
    storage_schema = _storage_schema_module()
    share_map = _share_map_module()
    parts = _parse_command_parts("map", args, logger=logger)
    if not parts:
        await tg_api.tg_send_message(
            chat_id,
            "用法：/map <分享链接或share_code>\n例：/map https://115.com/s/xxxxx 或 /map xxxxx",
        )
        return

    sc = _resolve_share_code(" ".join([str(x) for x in parts]).strip())
    if not sc:
        await tg_api.tg_send_message(chat_id, "❌ 未识别 share_code")
        return

    await asyncio.to_thread(storage_schema.init_db)
    row = await asyncio.to_thread(share_map.get_mapping, sc)
    if not row:
        await tg_api.tg_send_message(chat_id, f"ℹ️ 未找到绑定：{sc}")
        return

    await tg_api.tg_send_message(chat_id, _format_mapping_message(row))


async def run_unbind_command(chat_id: int, args: Any, *, logger: Any) -> None:
    tg_api = _tg_bot_api_module()
    storage_schema = _storage_schema_module()
    share_map = _share_map_module()
    parts = _parse_command_parts("unbind", args, logger=logger)
    if not parts:
        await tg_api.tg_send_message(
            chat_id,
            "用法：/unbind <分享链接或share_code>\n例：/unbind https://115.com/s/xxxxx 或 /unbind xxxxx",
        )
        return

    sc = _resolve_share_code(" ".join([str(x) for x in parts]).strip())
    if not sc:
        await tg_api.tg_send_message(chat_id, "❌ 未识别 share_code")
        return

    await asyncio.to_thread(storage_schema.init_db)
    row = await asyncio.to_thread(share_map.get_mapping, sc)
    ok = await asyncio.to_thread(share_map.delete_mapping, sc)
    if not ok:
        await tg_api.tg_send_message(chat_id, f"ℹ️ 未找到绑定：{sc}")
        return

    purged: list[str] = []
    try:
        tid = int((row or {}).get("tmdb_id")) if isinstance(row, dict) and row.get("tmdb_id") is not None else None
    except (ValueError, TypeError) as exc:
        logger.detail(
            "ℹ️ [命令处理]TMDB ID 解析失败：无法从绑定记录中提取 TMDB ID。"
            "可能原因：记录数据结构异常、TMDB ID 格式错误、或数据类型转换失败。"
            "影响：无法清理相关的学习缓存,但绑定记录已删除",
            row=str(row),
            error=type(exc).__name__,
        )
        tid = None

    if tid is not None:
        try:
            n1 = await asyncio.to_thread(_delete_title_mappings_by_tmdb_id, int(tid))
            n2 = await asyncio.to_thread(_delete_series_mappings_by_tmdb_id, int(tid))
            if int(n1 or 0) > 0:
                purged.append(f"title_cache:{int(n1)}")
            if int(n2 or 0) > 0:
                purged.append(f"series_cache:{int(n2)}")
        except Exception:
            logger.detail(
                "ℹ️ [命令处理]清理学习缓存失败：无法删除标题和剧集映射缓存。"
                "可能原因：数据库连接异常、删除操作失败、或模块导入错误。"
                "影响：旧的学习缓存可能仍然存在,下次遇到相同标题时可能误识别",
                exc_info=True,
            )
        try:
            from forward_bridge.sub_cache import invalidate_sub_entry

            invalidate_sub_entry(int(tid))
        except Exception as exc:
            logger.detail(
                "ℹ️ [命令处理]清理订阅缓存失败：无法从运行时缓存中移除订阅信息。"
                "可能原因：模块导入失败、缓存键不存在、或数据类型转换错误。"
                "影响：订阅缓存可能包含过期数据,但不影响解绑操作本身",
                tid=tid,
                error=type(exc).__name__,
            )

    extra = f"（已清理：{', '.join(purged)}）" if purged else ""
    await tg_api.tg_send_message(chat_id, f"✅ 已解除绑定：{sc}{extra}")


__all__ = ["run_map_command", "run_unbind_command"]
