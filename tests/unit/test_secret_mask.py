from core.secret_mask import mask_sensitive


def test_mask_sensitive_does_not_stringify_mapping_values() -> None:
    result = mask_sensitive({"EMBY_API_KEY": "supersecretvalue"})

    assert result == "****"
    assert "super" not in result
    assert "value" not in result
