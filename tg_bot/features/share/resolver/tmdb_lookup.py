"""Compatibility shim.

Share resolver implementation moved to :mod:`application.usecases.share_resolver`.
This module remains to preserve import paths.
"""

from application.usecases.share_resolver.tmdb_lookup import *  # noqa: F401,F403
