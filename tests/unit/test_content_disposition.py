from __future__ import annotations

from core.http.content_disposition import attachment_headers


def test_attachment_headers_do_not_emit_raw_quote_or_separator_in_filename_param() -> None:
    header = attachment_headers('evil"; foo=.txt')["Content-Disposition"]

    filename_part = header.split("; filename*=", 1)[0]
    assert filename_part.startswith('attachment; filename="')
    assert '"; foo=' not in filename_part
    assert filename_part.count('filename="') == 1
