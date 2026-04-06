from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any

from web_access.models import AccessPolicy, PageRequest


def _unique_exception_types(*groups: tuple[type[BaseException], ...]) -> tuple[type[BaseException], ...]:
    unique: list[type[BaseException]] = []
    for group in groups:
        for exc_type in group:
            if exc_type not in unique:
                unique.append(exc_type)
    return tuple(unique)


def _playwright_exception_types() -> tuple[type[BaseException], ...]:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    except ImportError:
        return ()
    return _unique_exception_types((PlaywrightError, PlaywrightTimeoutError))


_PLAYWRIGHT_EXCEPTIONS = _playwright_exception_types()

RECOVERABLE_BROWSER_EXCEPTIONS = _unique_exception_types(
    (
        OSError,
        TimeoutError,
        ValueError,
    ),
    _PLAYWRIGHT_EXCEPTIONS,
)

RECOVERABLE_OWNER_EXCEPTIONS = _unique_exception_types(
    (
        AttributeError,
        LookupError,
        OSError,
        RuntimeError,
        TimeoutError,
        TypeError,
        ValueError,
    ),
    _PLAYWRIGHT_EXCEPTIONS,
)


@dataclass(slots=True)
class CloakEffectiveConfig:
    values: dict[str, Any]
    internal_strategies: list[str]


async def maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def challenge_timeout_ms(request: PageRequest, policy: AccessPolicy) -> int:
    return int(request.timeout_ms or policy.timeout_ms or 15_000)


async def read_page_payload(page: Any, *, timeout_ms: int) -> tuple[str | None, str | None, str | None]:
    try:
        html = await maybe_await(page.content())
    except RECOVERABLE_OWNER_EXCEPTIONS:
        html = None
    try:
        text = await maybe_await(page.locator("body").inner_text(timeout=timeout_ms))
    except RECOVERABLE_OWNER_EXCEPTIONS:
        text = None
    try:
        title = await maybe_await(page.title())
    except RECOVERABLE_OWNER_EXCEPTIONS:
        title = None
    return html, text, title
