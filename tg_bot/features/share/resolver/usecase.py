"""Compatibility shim.

Share resolver implementation lives in :mod:`application.usecases.share_resolver`.

This module remains to preserve historic TG-bot import paths.

Note: ``from ... import *`` does not import names starting with an underscore,
so we explicitly re-export ``_resolve_tmdb_for_share``.
"""

from application.usecases.share_resolver.usecase import *  # noqa: F401,F403
from application.usecases.share_resolver.usecase import _resolve_tmdb_for_share  # noqa: F401
