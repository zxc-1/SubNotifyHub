from __future__ import annotations

from services.crawler.external_metadata_providers import _parse_javbus_metadata_html


def test_parse_javbus_metadata_html_extracts_safe_metadata_and_sample_video() -> None:
    html = """
    <html>
      <head><link rel="canonical" href="https://www.javbus.com/SSIS-001"></head>
      <body>
        <h3>SSIS-001 Beautiful Title</h3>
        <a class="bigImage" href="javascript:alert(1)">
          <img src="https://img.example/cover.jpg">
        </a>
        <p><span class="header">識別碼:</span> SSIS-001</p>
        <p><span class="header">發行日期:</span> 2024-01-02</p>
        <p><span class="header">製作商:</span><a>Studio Name</a></p>
        <p><span class="header">演員</span><a>Actor A</a><a>Actor B</a></p>
        <span class="genre"><a>高清</a></span>
        <span class="genre"><a>中字</a></span>
        <a class="sample-box" href="data:text/html,bad"><img src="data:image/png,bad"></a>
        <a class="sample-box" href="https://img.example/preview1.jpg"><img src="https://img.example/thumb1.jpg"></a>
        <video><source src="https://video.example/sample.mp4" type="video/mp4"></video>
      </body>
    </html>
    """

    meta = _parse_javbus_metadata_html("SSIS-001", html, base_url="https://www.javbus.com")

    assert meta.number == "SSIS-001"
    assert meta.provider == "javbus"
    assert meta.provider_url == "https://www.javbus.com/SSIS-001"
    assert meta.title == "SSIS-001 Beautiful Title"
    assert meta.release_date == "2024-01-02"
    assert meta.studio == "Studio Name"
    assert meta.actors == ["Actor A", "Actor B"]
    assert meta.tags == ["高清", "中字"]
    assert meta.cover_url == "https://img.example/cover.jpg"
    assert meta.preview_urls == ["https://img.example/preview1.jpg"]
    assert meta.sample_video_url == "https://video.example/sample.mp4"
