"""Cloud115 offline URL extraction wrapper.

Separated so the core parser aggregation stays thin and this piece can be
mocked in tests.
"""

from __future__ import annotations

from integrations.cloud115.extract import extract_cloud115_offline_urls

__all__ = ["extract_cloud115_offline_urls"]
