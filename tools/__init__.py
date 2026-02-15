"""Utility commands.

This package is intentionally dependency-free. Run with:
  python -m tools.cli <subcommand>

Note:
  Tools are often executed during release packaging. To guarantee we don't
  accidentally create ``__pycache__`` / ``*.pyc`` during those runs, we
  disable bytecode writing for this package.
"""

import sys

sys.dont_write_bytecode = True
