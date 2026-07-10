from services.crawler.numbering import extract_number, group_key_for_article


def test_extract_number_standard_code() -> None:
    assert extract_number("SSIS-001 [中文字幕] 1080P") == "SSIS-001"
    assert extract_number("ssis001 uncensored") == "SSIS-001"
    assert extract_number("ABP_123 HD") == "ABP-123"


def test_extract_number_fc2_ppv() -> None:
    assert extract_number("FC2-PPV-1234567 4K") == "FC2-PPV-1234567"
    assert extract_number("fc2 ppv 7654321") == "FC2-PPV-7654321"


def test_extract_number_strips_over_padded_zeros() -> None:
    # x1080x 等站把 3 位番号补零到 5 位（DASS-00914），归一去掉多余前导零。
    assert extract_number("DASS-00914") == "DASS-914"
    assert extract_number("dass_00914 1080p") == "DASS-914"
    # 补零形态与规范形态归一到同一结果（去重）。
    assert extract_number("DASS-914") == extract_number("DASS-00914")
    # 逗号双番号串（同片两种写法）归一后取首个规范番号。
    assert extract_number("DASS-914, DASS-00914") == "DASS-914"


def test_extract_number_keeps_canonical_three_digit_padding() -> None:
    # 片商真实的三位补零命名（SSIS-001）不得被误去零成 SSIS-1。
    assert extract_number("SSIS-001") == "SSIS-001"
    assert extract_number("DASS-00001") == "DASS-001"
    # FC2 长 ID 不参与前导零归一。
    assert extract_number("FC2-PPV-0123456") == "FC2-PPV-0123456"


def test_group_key_unifies_zero_padded_variants() -> None:
    assert group_key_for_article(number="DASS-914") == group_key_for_article(number="DASS-00914")


def test_canonicalize_number_zero_pad_and_fc2() -> None:
    from services.crawler.numbering import canonicalize_number

    # 单段标准番号：去多余前导零、保底三位。
    assert canonicalize_number("DASS-00914") == "DASS-914"
    assert canonicalize_number("SSIS-001") == "SSIS-001"
    assert canonicalize_number("RAS-0370") == "RAS-370"
    # FC2 前缀统一为 FC2-PPV-；尾部分片标记保留，不丢信息。
    assert canonicalize_number("FC2PPV-4678393") == "FC2-PPV-4678393"
    assert canonicalize_number("FC2-PPV-612111") == "FC2-PPV-612111"
    assert canonicalize_number("FC2PPV-4676867-GW") == "FC2-PPV-4676867-GW"
    # 逗号双写法取首个再归一。
    assert canonicalize_number("DASS-914, DASS-00914") == "DASS-914"


def test_canonicalize_number_leaves_multi_segment_and_suffixed_untouched() -> None:
    from services.crawler.numbering import canonicalize_number

    # 多段番号（前缀 + 子系列）：整串不匹配单段规则，原样保留，绝不丢段换前缀。
    assert canonicalize_number("ROSELIP-FETISH-1004") == "ROSELIP-FETISH-1004"
    assert canonicalize_number("PEEPSAMURAI-PV2472") == "PEEPSAMURAI-PV2472"
    # 站点前缀 + 带后缀素人番号：原样保留。
    assert canonicalize_number("C0930-KI210525") == "C0930-KI210525"
    assert canonicalize_number("MDSR-0005-3") == "MDSR-0005-3"
    # 无法解析 / 空：原样 / 空串。
    assert canonicalize_number("无番号") == "无番号"
    assert canonicalize_number("") == ""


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
