from services.crawler.numbering import extract_number, group_key_for_article


def test_extract_number_standard_code() -> None:
    assert extract_number("SSIS-001 [中文字幕] 1080P") == "SSIS-001"
    assert extract_number("ssis001 uncensored") == "SSIS-001"
    assert extract_number("ABP_123 HD") == "ABP-123"


def test_extract_number_fc2_ppv() -> None:
    assert extract_number("FC2-PPV-1234567 4K") == "FC2-PPV-1234567"
    assert extract_number("fc2 ppv 7654321") == "FC2-PPV-7654321"


def test_group_key_prefers_number_then_title() -> None:
    assert group_key_for_article(number="ssis-001", title="bad title") == "n:ssis-001"
    assert group_key_for_article(number="", title="SSIS001 HD") == "n:ssis-001"
    assert group_key_for_article(number="", title="无番号 测试 标题 1080p") == "t:无番号 测试 标题"


def test_item_upsert_number_fallback_uses_number_code_then_title() -> None:
    from crawler.models.types import Item
    from crawler.pipeline.item_upsert import _normalize_item_input

    with_number = _normalize_item_input(
        Item(
            source="demo",
            title="bad title SSIS-999",
            number="ssis001",
            code="ABP_123",
            magnet="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        )
    )
    assert with_number["number"] == "SSIS-001"

    with_code = _normalize_item_input(
        Item(
            source="demo",
            title="bad title SSIS-999",
            code="ABP_123",
            magnet="magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )
    )
    assert with_code["number"] == "ABP-123"

    with_title = _normalize_item_input(
        Item(
            source="demo",
            title="FC2 PPV 7654321 4K",
            magnet="magnet:?xt=urn:btih:cccccccccccccccccccccccccccccccccccccccc",
        )
    )
    assert with_title["number"] == "FC2-PPV-7654321"
