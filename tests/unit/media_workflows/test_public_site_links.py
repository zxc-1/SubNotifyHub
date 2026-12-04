import pytest

from services.media_workflows.stores.jobs import _public_result


@pytest.mark.parametrize(
    ("source", "address"),
    [
        ("re0", "https://re0.me/search?query=%E5%BD%B1%E7%89%87+%26+%231&type=multi&page=1"),
        ("dian115", "https://m.dian115.com/discover?q=Normal+film"),
        ("re0", "https://t.me/HDHiveBot"),
    ],
)
def test_job_view_preserves_only_an_ordinary_site_entry(source, address):
    result = _public_result({"source_id": source, "user_entry_url": address, "play_url": "https://cdn.invalid/grant"})
    assert result == {"source_id": source, "user_entry_url": address}


@pytest.mark.parametrize(
    ("source", "address"),
    [
        ("re0", "https://re0.me/search?query=Film&type=multi&page=1&token=private"),
        ("dian115", "https://m.dian115.com/discover?q=https%253A%252F%252F115.com%252Fs%252Fprivate"),
        ("re0", "https://other.invalid/search?query=Secret&type=multi&page=1"),
        ("re0", "https://t.me/HDHiveBot?start=private"),
        ("re0", "https://t.me/HDHiveBot#private"),
        ("re0", "https://re0.me@other.invalid/search?query=a&type=multi&page=1"),
        ("dian115", "https://m.dian115.com/discover?q=user+api_key%3Dsecret"),
        ("dian115", "https://m.dian115.com/discover?q=magnet%3A%3Fxt%3Dprivate"),
        ("dian115", "https://m.dian115.com/discover?q=pan.quark.cn%2Fs%2Fprivate"),
        ("re0", "https://m.dian115.com/discover?q=Normal+film"),
        ("manual", "https://t.me/HDHiveBot"),
    ],
)
def test_job_view_keeps_untrusted_or_credentialed_urls_out(source, address):
    assert _public_result({"source_id": source, "user_entry_url": address}) == {"source_id": source}
