from __future__ import annotations

from web_access.challenge_detectors import detect_http_challenge_kind


def test_detect_http_challenge_kind_returns_safe_gate_for_sehuatang_safeid_page() -> None:
    html = "<html><body><script>var safeid='abc123';</script></body></html>"

    kind = detect_http_challenge_kind(
        source="sehuatang",
        purpose="detail",
        html=html,
        status=200,
        headers={},
        final_url="https://sehuatang.org/thread-1-1-1.html",
    )

    assert kind == "safe_gate"


def test_detect_http_challenge_kind_returns_cf_js_challenge_for_cloudflare_block_page() -> None:
    html = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body></body></html>"
    headers = {"cf-mitigated": "challenge", "server": "cloudflare"}

    kind = detect_http_challenge_kind(
        source="x1080x",
        purpose="list",
        html=html,
        status=403,
        headers=headers,
        final_url="https://agaghhh.cc/forum.php?mod=forumdisplay&fid=244&page=1",
    )

    assert kind == "cf_js_challenge"


def test_detect_http_challenge_kind_returns_none_for_t66y_success_html() -> None:
    html = "<html><body><div class='tpc_content'>normal page</div></body></html>"

    kind = detect_http_challenge_kind(
        source="t66y",
        purpose="detail",
        html=html,
        status=200,
        headers={},
        final_url="https://t66y.com/htm_data/2605/26/7261777.html",
    )

    assert kind is None
