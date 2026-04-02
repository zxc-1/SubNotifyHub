from services.pages.view_models import DEFAULT_POSTERS, _fill_posters


def test_fill_posters_no_dead_loop_when_defaults_already_present():
    result = _fill_posters(list(DEFAULT_POSTERS), target=24)

    assert len(result) == 24
    assert result[: len(DEFAULT_POSTERS)] == DEFAULT_POSTERS


def test_fill_posters_respects_non_positive_target():
    assert _fill_posters(["a", "b"], target=0) == []
    assert _fill_posters(["a", "b"], target=-1) == []


def test_fill_posters_preserves_input_order_before_fallback():
    result = _fill_posters(["u1", "u2", "u1", "u3"], target=3)
    assert result == ["u1", "u2", "u3"]
