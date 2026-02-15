"""MediaHelp feature: service entrypoint (thin facade).

Keep stable imports for other packages.
"""

from .handlers import *  # noqa: F401,F403
from .ui import kb_back_to_link  # noqa: F401

__all__ = [*globals().get("__all__", []), "kb_back_to_link"]
