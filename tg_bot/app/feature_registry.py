"""Telegram bot feature registry.

This is a small plugin-style registry that lets feature slices register:
- callback_query routes (prefix-based)
- command handlers

Goals:
- Keep dispatcher logic table-driven.
- Make adding/removing features a one-place change.
- Avoid a monolithic "dispatcher_cb_routes.py" / "command_router.py" hardcode list.

Implementation is intentionally lightweight (no dynamic discovery) to avoid
import side effects.
"""

from __future__ import annotations

import importlib
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Sequence

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from tg_bot.common.callback_router import Route, prefix_route

biz = get_biz_logger(__name__)


def _get_feature_module_names() -> Sequence[str]:
    """Return enabled tg_bot feature module paths.

    P2: fully config-driven.
    - TG_BOT_FEATURES: base ordered list
    - TG_BOT_FEATURES_EXTRA: appended list
    - TG_BOT_FEATURES_DISABLED: remove items by module name (case-sensitive)
    """
    s = get_settings()
    base = list(getattr(s, "TG_BOT_FEATURES", []) or [])
    extra = list(getattr(s, "TG_BOT_FEATURES_EXTRA", []) or [])
    disabled = set(getattr(s, "TG_BOT_FEATURES_DISABLED", []) or [])

    out: list[str] = []
    seen: set[str] = set()
    for name in list(base) + list(extra):
        n = str(name or "").strip()
        if not n or n in disabled or n in seen:
            continue
        seen.add(n)
        out.append(n)
    return tuple(out)


class CallbackRegistry:
    def __init__(self) -> None:
        self.routes: List[Route] = []

    def add_prefix(self, prefix: str, handler: Callable[..., Awaitable[Any]], *, name: str = "") -> None:
        self.routes.append(prefix_route(prefix, handler, name=name or prefix))

    def extend(self, routes: Iterable[Route]) -> None:
        for r in routes:
            self.routes.append(r)


class CommandRegistry:
    def __init__(self) -> None:
        # cmd -> coroutine function (already closed over chat_id/user_id etc)
        self.routes: Dict[str, Callable[[], Awaitable[None]]] = {}

    def add(self, names: Sequence[str], fn: Callable[[], Awaitable[None]]) -> None:
        for n in names:
            k = str(n or "").strip().lstrip("/").lower()
            if not k:
                continue
            self.routes[k] = fn


def _iter_feature_modules() -> Iterable[Any]:
    for name in _get_feature_module_names():
        try:
            yield importlib.import_module(name)
        except Exception:
            biz.warning("⚠️ TG Bot 功能模块导入失败", 模块名=name, exc_info=True)


def build_callback_routes(*, builtin_routes: Sequence[Route]) -> List[Route]:
    reg = CallbackRegistry()
    reg.extend(builtin_routes)

    for mod in _iter_feature_modules():
        fn = getattr(mod, "register_callbacks", None)
        if callable(fn):
            try:
                fn(reg)
            except Exception:
                biz.warning("⚠️ TG Bot 回调注册失败", 模块名=getattr(mod, "__name__", "?"), exc_info=True)

    return list(reg.routes)


def build_command_routes(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    args: Sequence[str],
    arg_text: str,
    builtin_register: Callable[[CommandRegistry], None],
) -> Dict[str, Callable[[], Awaitable[None]]]:
    reg = CommandRegistry()

    # Builtins (menus etc.)
    try:
        builtin_register(reg)
    except Exception:
        biz.warning("⚠️ TG Bot 内置命令注册失败", exc_info=True)

    # Features
    for mod in _iter_feature_modules():
        fn = getattr(mod, "register_commands", None)
        if callable(fn):
            try:
                fn(
                    reg,
                    chat_id=chat_id,
                    user_id=user_id,
                    chat_type=chat_type,
                    args=list(args),
                    arg_text=str(arg_text or ""),
                )
            except Exception:
                biz.warning("⚠️ TG Bot 命令注册失败", 模块名=getattr(mod, "__name__", "?"), exc_info=True)

    return dict(reg.routes)
