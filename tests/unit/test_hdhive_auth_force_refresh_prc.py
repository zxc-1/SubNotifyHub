from __future__ import annotations

import time

from tg_bot.features.hdhive import auth


def test_get_token_force_refresh_does_not_return_stale_token_when_login_fails(monkeypatch) -> None:
    monkeypatch.setattr(auth, "_get_credentials", lambda: ("user", "pass"))
    monkeypatch.setattr(auth, "_do_login", lambda *_args, **_kwargs: (None, {}))
    auth._cached_token = "stale-token"
    auth._cached_exp = time.time() + 86400 * 10

    try:
        assert auth.get_token(force_refresh=True) is None
        assert auth._cached_token is None
        assert auth._cached_exp == 0.0
    finally:
        auth.clear_token()
