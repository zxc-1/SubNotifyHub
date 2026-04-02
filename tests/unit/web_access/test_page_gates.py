from __future__ import annotations

from web_access.executors.stealth_backends.common import ADULT_GATE_SELECTORS, looks_like_adult_gate_payload


def test_looks_like_adult_gate_payload_detects_sehuatang_safe_gate() -> None:
    html = """
    <html>
      <head><title>SEHUATANG.ORG</title><script src="static/safe/js/web.js"></script></head>
      <body>
        <script>var safeid='abc123';</script>
        <a href="./" class="enter-btn">满18岁，请点此进入</a>
        <a href="./" class="enter-btn">If you are over 18，please click here</a>
      </body>
    </html>
    """

    assert looks_like_adult_gate_payload(html=html, text="满18岁，请点此进入", title="SEHUATANG.ORG") is True


def test_adult_gate_selectors_cover_cn_and_en_entry_links() -> None:
    assert "a:has-text('满18岁，请点此进入')" in ADULT_GATE_SELECTORS
    assert "a:has-text('If you are over 18')" in ADULT_GATE_SELECTORS
