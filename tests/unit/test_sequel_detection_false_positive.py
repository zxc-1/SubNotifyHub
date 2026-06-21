from application.usecases.share_resolver.sequel_detection import detect_sequel_markers, extract_base_title


def test_trailing_pronoun_i_is_not_standalone_roman_sequel_marker():
    result = detect_sequel_markers("The King and I")

    assert result["has_sequel_marker"] is False
    assert result["sequel_number"] is None
    assert extract_base_title("The King and I") == "The King and I"
