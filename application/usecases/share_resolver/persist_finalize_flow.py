from __future__ import annotations

from importlib import import_module


def _persist_module():
    return import_module("application.usecases.share_resolver.persist")


_SHARED_FINALIZE = None


async def finalize(**kwargs):
    shared_finalize = _SHARED_FINALIZE or vars(_persist_module())["finalize"]
    return await shared_finalize(**kwargs)


__all__ = ["finalize"]
