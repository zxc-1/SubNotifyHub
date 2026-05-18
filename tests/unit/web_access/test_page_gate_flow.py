from __future__ import annotations

from crawler.utils.anti_bot import extract_sehuatang_safeid, looks_like_sehuatang_safe_gate


def test_sehuatang_gate_adapter_maps_safeid_to_cookie_state() -> None:
    html = """
    <html>
      <head><title>SEHUATANG.ORG</title><script src="static/safe/js/web.js"></script></head>
      <body>
        <script>var safeid='abc123';</script>
        <a href="./" class="enter-btn">满18岁，请点此进入</a>
      </body>
    </html>
    """

    assert looks_like_sehuatang_safe_gate(html) is True
    assert extract_sehuatang_safeid(html) == "abc123"
