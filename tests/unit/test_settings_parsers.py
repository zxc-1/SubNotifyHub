from settings.parsers import parse_env_int_list


def test_parse_env_int_list_salvages_json_array_with_missing_closing_bracket() -> None:
    assert parse_env_int_list("[1,2", field="TG_BOT_ALLOWED_USER_IDS") == [1, 2]
