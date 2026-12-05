import pytest

from domain.media_workflows.errors import MediaWorkflowError


def test_native_selector_never_returns_remote_fallback():
    from application.usecases.subscription_entrypoints import select_subscription_backend

    native, remote = object(), object()
    assert select_subscription_backend("native", native=native, mediahelp=remote) is native
    assert select_subscription_backend("mediahelp", native=native, mediahelp=remote) is remote
    with pytest.raises(MediaWorkflowError) as err:
        select_subscription_backend("native", native=None, mediahelp=remote)
    assert err.value.code == "MEDIA_RUNTIME_UNAVAILABLE"


def test_removed_legacy_search_sources_are_explicit_and_remaining_order_is_preserved():
    from application.usecases.subscription_entrypoints import normalize_legacy_search

    fields, warnings = normalize_legacy_search(
        " first, second,first ",
        ["pansou", "nullbr", "tg", "future"],
        tg_public=True,
        tg_private=False,
    )
    assert fields == {"search_keywords": ["first", "second"], "search_sources": ["pansou", "tg_public"]}
    assert [warning["code"] for warning in warnings] == ["SOURCE_REMOVED", "SEARCH_CHANNEL_UNAVAILABLE", "SEARCH_SOURCE_UNSUPPORTED"]


def test_selected_facade_rejects_invalid_runtime_configuration(monkeypatch):
    from types import SimpleNamespace

    from application.usecases import subscription_entrypoints as entrypoints

    monkeypatch.setattr(entrypoints, "get_settings", lambda: SimpleNamespace(MEDIA_SUBSCRIPTION_BACKEND="unrecognized"))
    with pytest.raises(MediaWorkflowError) as error:
        entrypoints.get_subscription_backend()
    assert error.value.code == "VALIDATION_ERROR"
