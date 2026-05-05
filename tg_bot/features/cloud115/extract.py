"""Cloud115 offline URL extraction helpers.

Canonical implementation lives in :mod:`integrations.cloud115.extract`.

This module intentionally re-exports *all* symbols (including leading-underscore
helpers/regexes) used by the Cloud115 Telegram UI layer. This keeps the feature
package stable while allowing the real parsing logic to live in the integrations
layer (so it can be reused without importing the full TG feature facade).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from integrations.cloud115.extract import (
        _decode_wrapped_link,
        _extract_cloud115_offline_urls,
        _extract_task_hint_from_resp,
        _magnet_min_url,
        _offline_key,
        _offline_title_and_brief,
        extract_cloud115_offline_urls,
    )

    __all__: list[str] = [
        "_decode_wrapped_link",
        "_extract_cloud115_offline_urls",
        "_extract_task_hint_from_resp",
        "_magnet_min_url",
        "_offline_key",
        "_offline_title_and_brief",
        "extract_cloud115_offline_urls",
    ]


def _impl_module():
    from integrations.cloud115 import extract

    return extract


def _impl_exports() -> list[str]:
    impl = _impl_module()
    explicit_all = getattr(impl, "__all__", None)
    if explicit_all is not None:
        return [str(name) for name in explicit_all if str(name)]
    return [name for name in dir(impl) if not name.startswith("__")]


if not TYPE_CHECKING:
    __all__ = _impl_exports()


def __getattr__(name: str):
    impl = _impl_module()
    if hasattr(impl, name):
        return getattr(impl, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_impl_exports()))
