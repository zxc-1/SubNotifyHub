"""Dashboard service layer.

Engineering goals:
- Keep FastAPI routes thin (HTTP concerns only).
- Centralize best-effort degradation and response shaping.
- Make business logic unit-testable via injected settings/app state.
"""

from __future__ import annotations
