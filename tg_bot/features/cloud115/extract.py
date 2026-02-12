from __future__ import annotations

"""Cloud115 offline URL extraction helpers.

Canonical implementation lives in :mod:`integrations.cloud115.extract`.

This module intentionally re-exports *all* symbols (including leading-underscore
helpers/regexes) used by the Cloud115 Telegram UI layer. This keeps the feature
package stable while allowing the real parsing logic to live in the integrations
layer (so it can be reused without importing the full TG feature facade).
"""

from integrations.cloud115 import extract as _impl

for _name in dir(_impl):
    if _name.startswith("__"):
        continue
    globals()[_name] = getattr(_impl, _name)

del _impl
globals().pop("_name", None)
