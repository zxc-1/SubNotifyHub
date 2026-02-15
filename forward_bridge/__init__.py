"""Forward bridge package.

This package exposes a convenience FastAPI app entrypoint.
"""

from .main import app as app

__all__ = [
    "app",
]
