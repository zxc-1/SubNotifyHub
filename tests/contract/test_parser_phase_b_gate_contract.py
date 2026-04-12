from tg_bot.common.parse_models import ParsedInboundMessage
from tg_bot.common.parser import parse_incoming_message, parse_incoming_text


def test_parser_phase_b_contract_keeps_url_first_title_after_raw_lines() -> None:
    text = "https://115cdn.com/s/demo?password=abcd\n🎥 斗牛 (2009)"

    parsed = parse_incoming_message(text)
    legacy = parse_incoming_text(text)

    assert isinstance(parsed, ParsedInboundMessage)
    assert "\n" in (parsed.hint_text_raw or "")
    assert "\n" in (legacy.get("hint_text_raw") or "")


def test_parser_phase_b_contract_returns_explicit_message_model() -> None:
    magnet = "magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678"

    result = parse_incoming_message(magnet)

    assert isinstance(result, ParsedInboundMessage)
    assert result.kind == "url_sets"
    assert result.offline_urls == [magnet]
