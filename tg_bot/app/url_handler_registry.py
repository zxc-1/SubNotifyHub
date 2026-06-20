"""URL handler registry for tg_bot.

This is a small plugin-style registry (similar to :mod:`tg_bot.app.feature_registry`)
that lets feature slices register handlers for special URL patterns.

Motivation:
  - Keep :mod:`tg_bot.app.router` orchestration stable and table-driven.
  - Add/remove URL features without editing the central router.

Design:
  - Features expose a `register_url_handlers(reg)` function.
  - Each handler provides a lightweight `match(url)` predicate and an async
    `handle_one(...)` implementation.
  - Handlers may *consume* a URL (return True) so it won't fall through to other
    summarizers.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Sequence

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from tg_bot.app.feature_flags import is_feature_module_enabled

biz = get_biz_logger(__name__)


def _get_feature_module_names(settings: Any | None = None) -> Sequence[str]:
    s = settings if settings is not None else get_settings()
    base = list(getattr(s, "TG_BOT_FEATURES", []) or [])
    extra = list(getattr(s, "TG_BOT_FEATURES_EXTRA", []) or [])
    disabled = set(getattr(s, "TG_BOT_FEATURES_DISABLED", []) or [])

    out: list[str] = []
    seen: set[str] = set()
    for name in list(base) + list(extra):
        n = str(name or "").strip()
        if not n or n in disabled or n in seen:
            continue
        if not is_feature_module_enabled(n, s):
            continue
        seen.add(n)
        out.append(n)
    return tuple(out)


def _iter_feature_modules() -> Iterable[Any]:
    for name in _get_feature_module_names():
        try:
            yield importlib.import_module(name)
        except Exception:
            biz.warn("⚠️ TG Bot 功能模块导入失败：无法 import 功能模块，将跳过该模块。建议检查模块路径是否正确以及依赖是否已安装。", 模块名=name, exc_info=True)


UrlMatch = Callable[[str], bool]
UrlHandleOne = Callable[..., Awaitable[bool]]


@dataclass(frozen=True)
class UrlHandler:
    name: str
    match: UrlMatch
    handle_one: UrlHandleOne


class UrlHandlerRegistry:
    def __init__(self) -> None:
        self.handlers: List[UrlHandler] = []

    def add(self, *, name: str, match: UrlMatch, handle_one: UrlHandleOne) -> None:
        self.handlers.append(UrlHandler(name=str(name or "").strip() or "(unnamed)", match=match, handle_one=handle_one))


def build_url_handlers(*, builtin: Sequence[UrlHandler] | None = None) -> List[UrlHandler]:
    reg = UrlHandlerRegistry()
    if builtin:
        reg.handlers.extend(list(builtin))

    for mod in _iter_feature_modules():
        fn = getattr(mod, "register_url_handlers", None)
        if callable(fn):
            try:
                fn(reg)
            except Exception:
                biz.warn(
                    "⚠️ TG Bot URL 处理器注册失败：模块 register_url_handlers 执行异常，将跳过该模块 URL 处理器。建议检查该模块的 URL 匹配/处理逻辑。",
                    模块名=getattr(mod, "__name__", "?"),
                    exc_info=True,
                )

    return list(reg.handlers)


async def dispatch_and_consume_urls(
    *,
    handlers: Sequence[UrlHandler],
    chat_id: int,
    user_id: int,
    chat_type: str,
    urls: List[str],
    ctx_map: Dict[str, Any] | None,
) -> None:
    """Dispatch URLs to handlers and remove consumed URLs in-place."""

    if not handlers or not urls:
        return

    if ctx_map is None:
        ctx_map = {}

    # Iterate on a copy since we may remove items.
    for u in list(urls):
        for h in handlers:
            ok = False
            try:
                ok = bool(h.match(u))
            except Exception:
                biz.detail(
                    "ℹ️ [URL处理器]URL 处理器匹配出错：处理器的 match 函数执行时发生异常。"
                    "可能原因：URL 格式异常、正则表达式错误、或匹配逻辑异常。"
                    "影响：该 URL 不会被此处理器处理,会尝试其他处理器",
                    处理器=h.name,
                    URL=u,
                    exc_info=True,
                )
                ok = False
            if not ok:
                continue

            try:
                consumed = await h.handle_one(
                    chat_id=chat_id,
                    user_id=user_id,
                    chat_type=chat_type,
                    url=u,
                    ctx=ctx_map.get(u),
                )
            except Exception:
                biz.detail(
                    "ℹ️ [URL处理器]URL 处理器执行出错：处理器的 handle_one 函数执行时发生异常。"
                    "可能原因：网络请求失败、数据解析错误、或处理逻辑异常。"
                    "影响：该 URL 不会被此处理器消费,会继续流转到其他处理流程",
                    处理器=h.name,
                    URL=u,
                    exc_info=True,
                )
                consumed = False

            if consumed:
                try:
                    urls.remove(u)
                except Exception:
                    biz.detail(
                        "ℹ️ [URL处理器]移除已消费 URL 失败：无法从 URL 列表中删除已处理的 URL。"
                        "可能原因：URL 不在列表中、列表已被修改、或列表操作异常。"
                        "影响：该 URL 可能被重复处理,但通常会被后续逻辑忽略",
                        exc_info=True,
                    )
                    pass
                try:
                    ctx_map.pop(u, None)
                except Exception:
                    biz.detail(
                        "ℹ️ [URL处理器]移除 URL 上下文失败：无法从上下文映射中删除已处理 URL 的上下文。"
                        "可能原因：上下文映射不是字典、URL 不在映射中、或字典操作异常。"
                        "影响：上下文数据可能残留在内存中,但不影响功能",
                        exc_info=True,
                    )
                    pass
                break
