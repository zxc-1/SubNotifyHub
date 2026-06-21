from __future__ import annotations

from integrations.cloud115.extract import extract_cloud115_offline_urls


def test_extract_ed2k_uppercase_hash_and_missing_term() -> None:
    # Typical telegra rendering: line breaks and missing "|/" terminator.
    text = "ed2k://|file|HMN-663-C.mkv|7226057618|\nB387BD49D4A858FEE3CA071025848F41|"
    got = extract_cloud115_offline_urls(text)
    assert got == ["ed2k://|file|HMN-663-C.mkv|7226057618|b387bd49d4a858fee3ca071025848f41|/"]


def test_extract_ed2k_fullwidth_pipes_nfkc() -> None:
    # Some sources use full-width vertical bar '｜' to avoid auto-linking.
    text = "ed2k://｜file｜HMN-663-C.mkv｜7226057618｜B387BD49D4A858FEE3CA071025848F41｜"
    got = extract_cloud115_offline_urls(text)
    assert got == ["ed2k://|file|HMN-663-C.mkv|7226057618|b387bd49d4a858fee3ca071025848f41|/"]


def test_extract_ed2k_html_br_wbr_breaks() -> None:
    # Telegra may inject <br> / <wbr> which breaks the url visually.
    html = "<p>ed2k://|file|HMN-663-C.mkv|7226057618|<br/>B387BD49D4A858FEE3CA071025848F41|<wbr></p>"
    got = extract_cloud115_offline_urls(html)
    assert got == ["ed2k://|file|HMN-663-C.mkv|7226057618|b387bd49d4a858fee3ca071025848f41|/"]


def test_extract_ed2k_invalid_limit_degrades_to_unlimited() -> None:
    text = "magnet:?xt=urn:btih:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    got = extract_cloud115_offline_urls(text, limit="x")
    assert got == [text]
