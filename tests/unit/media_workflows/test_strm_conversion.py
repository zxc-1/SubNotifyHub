import pytest

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.strm.conversion import convert_content, convert_url, url_parameters


def test_url_conversion_prefers_first_new_value_then_old_or_default():
    url = "http://origin.test:8091/watch?old=old1&old=old2&new=kept&new=ignored&id=abc&flag=#fragment"
    mappings = [
        {"old_name": "old", "new_name": "new", "default_value": "default"},
        {"old_name": "id", "new_name": "identity"},
        {"old_name": "missing", "new_name": "added", "default_value": "测试"},
        {"old_name": "flag", "new_name": "forced", "default_value": "yes", "force_override": True},
    ]

    assert convert_url(url, mappings, {"protocol": "https", "host": "::1", "port": "", "path": "/emby"}) == (
        "https://[::1]:8091/emby?new=kept&identity=abc&added=%E6%B5%8B%E8%AF%95&forced=yes"
    )


def test_url_parameters_keep_first_and_preserve_empty_value():
    assert url_parameters("https://media.test/watch?x=&x=another&label=two+words#secret") == {"x": "", "label": "two words"}


def test_conversion_can_override_existing_target_and_string_port():
    assert (
        convert_url(
            "http://origin.test:80/watch?new=kept&old=ignored",
            [{"old_name": "old", "new_name": "new", "default_value": "", "force_override": True}],
            {"port": "9443"},
        )
        == "http://origin.test:9443/watch?new="
    )


@pytest.mark.parametrize("url", ["javascript:alert(1)", "/relative", "http://host:invalid/path", "http://host/path\nhttp://another/path"])
def test_invalid_playback_url_fails_without_request(url):
    with pytest.raises(MediaWorkflowError) as error:
        convert_url(url)
    assert error.value.code == "VALIDATION_ERROR"


def test_conversion_preserves_bom_and_surrounding_whitespace():
    original = b"\xef\xbb\xbf\r\n\thttp://media.test/watch?old=1#anchor \r\n"
    expected = b"\xef\xbb\xbf\r\n\thttp://media.test/watch?new=1 \r\n"
    assert convert_content(original, [{"old_name": "old", "new_name": "new"}], None) == expected
