from __future__ import annotations

import asyncio

import httpx

from services.crawler import external_metadata_providers as providers_module
from services.crawler.external_metadata_providers import (
    _avwiki_detail_from_search,
    _fc2_article_id,
    _javdb_detail_path_from_search,
    _parse_avwiki_search_html,
    _parse_fc2_metadata_html,
    _parse_javbus_metadata_html,
    _parse_javdb_metadata_html,
    fetch_fc2_metadata,
    fetch_javbus_metadata,
)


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
        <p><span class="header">長度:</span> 171分鐘</p>
        <p><span class="header">導演:</span><a>Director A</a></p>
        <p><span class="header">製作商:</span><a>Studio Name</a></p>
        <p><span class="header">發行商:</span><a>Label Name</a></p>
        <p><span class="header">系列:</span><a>Series Name</a></p>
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
    assert meta.runtime == "171分鐘"
    assert meta.director == "Director A"
    assert meta.studio == "Studio Name"
    assert meta.label == "Label Name"
    assert meta.series == "Series Name"
    assert meta.actors == ["Actor A", "Actor B"]
    assert meta.tags == ["高清", "中字"]
    assert meta.cover_url == "https://img.example/cover.jpg"
    assert meta.preview_urls == ["https://img.example/preview1.jpg"]
    assert meta.sample_video_url == "https://video.example/sample.mp4"


def test_parse_javbus_metadata_html_extracts_actor_from_star_box_without_genre_leak() -> None:
    html = """
    <html>
      <head><link rel="canonical" href="https://www.javbus.com/SNOS-155"></head>
      <body>
        <h3>SNOS-155 Real Title</h3>
        <p><span class="header">發行日期:</span> 2026-04-23</p>
        <p><span class="header">長度:</span> 171分鐘</p>
        <p><span class="header">導演:</span><a>嵐山みちる</a></p>
        <p><span class="header">製作商:</span><a>エスワン ナンバーワンスタイル</a></p>
        <p><span class="header">發行商:</span><a>S1 NO.1 STYLE</a></p>
        <p><span class="header">系列:</span><a>新人NO.1 STYLE</a></p>
        <span class="genre"><a>口交</a></span>
        <span class="genre"><a>巨乳</a></span>
        <div class="star-show"><span class="header">演員:</span></div>
        <div class="star-box"><div class="star-name"><a href="/star/14r5">白花にあ</a></div></div>
      </body>
    </html>
    """

    meta = _parse_javbus_metadata_html("SNOS-155", html, base_url="https://www.javbus.com")

    assert meta.runtime == "171分鐘"
    assert meta.director == "嵐山みちる"
    assert meta.label == "S1 NO.1 STYLE"
    assert meta.series == "新人NO.1 STYLE"
    assert meta.actors == ["白花にあ"]
    assert meta.tags == ["口交", "巨乳"]


def test_fetch_javbus_metadata_auto_confirms_age_verification(monkeypatch) -> None:
    age_html = """
    <html>
      <head><link rel="canonical" href="https://www.javbus.com/doc/driver-verify?referer=https%3A%2F%2Fwww.javbus.com%2FSIRO-5646"></head>
      <title>Age Verification JavBus - JavBus</title>
      <body>
        <div id="ageVerify">
          <form method="post" action="">
            <input id="submit" type="submit" name="Submit" value="確認">
          </form>
        </div>
      </body>
    </html>
    """
    detail_html = """
    <html>
      <head><link rel="canonical" href="https://www.javbus.com/SIRO-5646"></head>
      <body>
        <h3>SIRO-5646 Real Detail</h3>
        <p><span class="header">發行日期:</span> 2024-04-24</p>
        <p><span class="header">製作商:</span><a>MGS</a></p>
        <p><span class="header">演員</span><a>Actor A</a></p>
        <span class="genre"><a>巨乳</a></span>
      </body>
    </html>
    """
    calls: list[tuple[str, str, dict[str, str]]] = []

    def response(method: str, url: str, text: str) -> httpx.Response:
        return httpx.Response(200, request=httpx.Request(method, url), text=text)

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args) -> None:
            del args

        async def get(self, url: str) -> httpx.Response:
            calls.append(("GET", url, {}))
            return response("GET", url, age_html if len([c for c in calls if c[0] == "GET"]) == 1 else detail_html)

        async def post(self, url: str, *, data=None, headers=None) -> httpx.Response:
            calls.append(("POST", url, dict(data or {})))
            return response("POST", url, detail_html)

    monkeypatch.setattr(providers_module.httpx, "AsyncClient", FakeAsyncClient)

    meta = asyncio.run(fetch_javbus_metadata("SIRO-5646"))

    assert calls == [
        ("GET", "https://www.javbus.com/SIRO-5646", {}),
        ("POST", "https://www.javbus.com/SIRO-5646", {"Submit": "確認"}),
    ]
    assert meta.title == "SIRO-5646 Real Detail"
    assert meta.release_date == "2024-04-24"
    assert meta.studio == "MGS"
    assert meta.actors == ["Actor A"]
    assert meta.tags == ["巨乳"]


def test_parse_avwiki_search_html_extracts_mgs_numeric_prefix_metadata() -> None:
    html = """
    <article class="archive-list">
      <div class="eye-catch">
        <a class="image-link-border" href="https://www.mgstage.com/product/product_detail/336KNB-409/?aff=x">
          <img
            data-src="https://image.mgstage.com/images/kanbi/336knb/409/pf_t1_336knb-409.jpg"
            data-srcset="
              https://image.mgstage.com/images/kanbi/336knb/409/pf_o1_336knb-409.jpg 147w,
              https://image.mgstage.com/images/kanbi/336knb/409/pb_p_336knb-409.jpg 504w
            "
            alt="【旦那はもはや空気】結婚5年、夫の指先すら拒む熟れ妻が秘めた淫らな願望。"
          />
        </a>
      </div>
      <header class="archive-header">
        <h2 class="archive-header-title">
          <a href="https://www.mgstage.com/product/product_detail/336KNB-409/?aff=x"
             title="【旦那はもはや空気】結婚5年、夫の指先すら拒む熟れ妻が秘めた淫らな願望。">【旦那はもはや空気】結婚5年 … </a>
        </h2>
        <ul class="post-meta clearfix">
          <li class="actress-name"><i class="fa fa-venus"></i><a href="https://av-wiki.net/av-actress/yasuda-masaki/" rel="tag">保田真咲</a></li>
          <li><i class="fa fa-clone"></i><a href="https://av-wiki.net/mgstage/kanbi/knb/series-id-103192/">全国人妻えろ図鑑</a></li>
          <li><i class="fa fa-circle-o"></i>336KNB-409</li>
          <li><i class="fa fa-clock-o"></i><time class="date published updated" datetime="2026-04-23">2026-04-23</time></li>
        </ul>
      </header>
      <div class="read-more"><a href="https://av-wiki.net/336knb-409/">続きを読む</a></div>
      <ul class="link-wrapper"><li><a href="https://www.mgstage.com/product/product_detail/336KNB-409/?aff=x">MGS</a></li></ul>
    </article>
    """

    meta = _parse_avwiki_search_html("336KNB-409", html, base_url="https://av-wiki.net")

    assert meta.number == "336KNB-409"
    assert meta.provider == "avwiki"
    assert meta.provider_url == "https://av-wiki.net/336knb-409/"
    assert meta.title == "【旦那はもはや空気】結婚5年、夫の指先すら拒む熟れ妻が秘めた淫らな願望。"
    assert meta.release_date == "2026-04-23"
    assert meta.studio == "MGS"
    assert meta.actors == ["保田真咲"]
    assert meta.tags == ["全国人妻えろ図鑑"]
    assert meta.cover_url == "https://image.mgstage.com/images/kanbi/336knb/409/pb_p_336knb-409.jpg"
    assert meta.preview_urls == ["https://image.mgstage.com/images/kanbi/336knb/409/pf_o1_336knb-409.jpg"]
    assert meta.raw["source_url"] == "https://www.mgstage.com/product/product_detail/336KNB-409/?aff=x"


def test_avwiki_detail_from_search_picks_exact_number_match() -> None:
    html = """
    <article class="archive-list"><a title="wrong" href="https://www.mgstage.com/product/product_detail/336KNB-410/">x</a><li>336KNB-410</li></article>
    <article class="archive-list"><a title="right" href="https://www.mgstage.com/product/product_detail/336KNB-409/">x</a><li>336KNB-409</li></article>
    """

    assert _avwiki_detail_from_search("336KNB-409", html) != ""


def test_javdb_detail_path_from_search_picks_exact_number_match() -> None:
    html = """
    <div class="movie-list">
      <a href="/v/aaaaa" class="box"><div class="video-title"><strong>SSIS-002</strong> 別の作品</div></a>
      <a href="/v/bbbbb" class="box"><div class="video-title"><strong>SSIS-001</strong> ちょうど一致</div></a>
      <a href="/v/ccccc" class="box"><div class="video-title"><strong>SSIS-0011</strong> 前綴だけ</div></a>
    </div>
    """

    assert _javdb_detail_path_from_search("SSIS-001", html) == "/v/bbbbb"


def test_javdb_detail_path_from_search_returns_empty_when_no_exact_match() -> None:
    html = """
    <div class="movie-list">
      <a href="/v/aaaaa" class="box"><div class="video-title"><strong>SSIS-999</strong> 無関係</div></a>
    </div>
    """

    assert _javdb_detail_path_from_search("SSIS-001", html) == ""


def test_parse_javdb_metadata_html_extracts_safe_metadata() -> None:
    html = """
    <html>
      <head><link rel="canonical" href="https://javdb.com/v/bbbbb"></head>
      <body>
        <h2 class="title is-4"><strong>SSIS-001</strong><strong class="current-title">綺麗なタイトル</strong></h2>
        <div class="column-video-cover">
          <a href="javascript:alert(1)"><img src="https://c0.jdbstatic.com/cover.jpg"></a>
        </div>
        <nav class="movie-panel-info">
          <div class="panel-block"><strong>番號:</strong><span class="value"><a>SSIS-001</a></span></div>
          <div class="panel-block"><strong>日期:</strong><span class="value">2024-01-02</span></div>
          <div class="panel-block"><strong>片商:</strong><span class="value"><a>S1 NO.1 STYLE</a></span></div>
          <div class="panel-block"><strong>評分:</strong><span class="value">4.32分, 由 1000人評價</span></div>
          <div class="panel-block"><strong>類別:</strong><span class="value"><a>高清</a><a>單體作品</a></span></div>
          <div class="panel-block"><strong>演員:</strong><span class="value"><a>女優A</a><a>女優B</a></span></div>
        </nav>
        <div class="preview-images">
          <a class="tile-item" href="data:text/html,bad"><img src="data:image/png,bad"></a>
          <a class="tile-item" href="https://c0.jdbstatic.com/preview1.jpg"><img src="https://c0.jdbstatic.com/thumb1.jpg"></a>
          <a class="tile-item" href="https://c0.jdbstatic.com/preview2.jpg"></a>
        </div>
      </body>
    </html>
    """

    meta = _parse_javdb_metadata_html("SSIS-001", html, base_url="https://javdb.com")

    assert meta.number == "SSIS-001"
    assert meta.provider == "javdb"
    assert meta.provider_url == "https://javdb.com/v/bbbbb"
    assert meta.title == "綺麗なタイトル"
    assert meta.release_date == "2024-01-02"
    assert meta.studio == "S1 NO.1 STYLE"
    assert meta.actors == ["女優A", "女優B"]
    assert meta.tags == ["高清", "單體作品"]
    assert meta.cover_url == "https://c0.jdbstatic.com/cover.jpg"
    assert meta.preview_urls == [
        "https://c0.jdbstatic.com/preview1.jpg",
        "https://c0.jdbstatic.com/preview2.jpg",
    ]
    assert meta.rating == 4.32


def test_parse_javdb_preview_urls_keeps_only_sample_images() -> None:
    """详情页下方的「相关影片」(.tile-images) 链到 /v/xxx，未登录时还有 /login，都不是预览图。"""
    html = """
    <html><body>
      <div class="preview-images">
        <a class="preview-video-container" href="#preview-video"><img src="https://c0.jdbstatic.com/samples/ab/cover_s.jpg"></a>
        <a class="tile-item" href="https://c0.jdbstatic.com/samples/ab/sample_0.jpg"><img src="https://c0.jdbstatic.com/samples/ab/sample_0_s.jpg"></a>
        <a class="tile-item" href="https://c0.jdbstatic.com/samples/ab/sample_1.jpg"></a>
      </div>
      <div class="tile-images tile-small">
        <div class="tile-item"><a href="/v/zzzzz"><img src="https://c0.jdbstatic.com/covers/zz/zzzzz.jpg"></a></div>
        <a href="/login">登入後查看更多</a>
      </div>
    </body></html>
    """

    meta = _parse_javdb_metadata_html("SSIS-001", html, base_url="https://javdb.com")

    assert meta.preview_urls == [
        "https://c0.jdbstatic.com/samples/ab/sample_0.jpg",
        "https://c0.jdbstatic.com/samples/ab/sample_1.jpg",
    ]


def test_fc2_article_id_accepts_common_number_variants() -> None:
    assert _fc2_article_id("FC2-PPV-4885918") == "4885918"
    assert _fc2_article_id("FC2PPV4885918") == "4885918"
    assert _fc2_article_id("FC2 4885918") == "4885918"


def test_parse_fc2_metadata_html_extracts_official_page_metadata() -> None:
    html = """
    <html>
      <head>
        <meta property="og:title" content="FC2-PPV-4885918 Official FC2 Title">
        <meta property="og:description" content="FC2-PPV-4885918 official summary">
        <meta property="og:image" content="https://storage200000.contents.fc2.com/file/cover.jpg">
        <script type="application/ld+json">
        {
          "@type": "Product",
          "productID": "4885918",
          "name": "Official FC2 Title",
          "aggregateRating": {"ratingValue": 5},
          "brand": {
            "url": "https://adult.contents.fc2.com/users/seller-id/"
          },
          "offers": {
            "url": "https://adult.contents.fc2.com/article/4885918/"
          }
        }
        </script>
      </head>
      <body>
        <section class="items_comment_sellerBox">
          <h3>販売者情報</h3>
          <h4><a href="https://adult.contents.fc2.com/users/seller-id/">Sample Seller</a></h4>
        </section>
        <section class="items_article_TagArea">
          <a class="tag tagTag" data-tag="素人" href="/search/?tag=x">素人</a>
          <a class="tag tagTag" data-tag="巨乳" href="/search/?tag=y">巨乳</a>
        </section>
        <div class="items_article_softDevice"><p>販売日 : 2026/04/23</p></div>
        <div class="items_article_softDevice"><p>商品ID : FC2 PPV 4885918</p></div>
        <ul class="items_article_SampleImagesArea">
          <li><a href="//contents-thumbnail2.fc2.com/w1280/storage.example/sample1.jpg"><img src="//thumb.example/sample1.jpg"></a></li>
          <li><a href="//contents-thumbnail2.fc2.com/w1280/storage.example/sample2.jpg"><img src="//thumb.example/sample2.jpg"></a></li>
        </ul>
      </body>
    </html>
    """

    meta = _parse_fc2_metadata_html("FC2-PPV-4885918", html, base_url="https://adult.contents.fc2.com/article/4885918/")

    assert meta.number == "FC2-PPV-4885918"
    assert meta.provider == "fc2"
    assert meta.provider_url == "https://adult.contents.fc2.com/article/4885918/"
    assert meta.title == "FC2-PPV-4885918 Official FC2 Title"
    assert meta.release_date == "2026-04-23"
    assert meta.studio == "Sample Seller"
    assert meta.tags == ["素人", "巨乳"]
    assert meta.cover_url == "https://storage200000.contents.fc2.com/file/cover.jpg"
    assert meta.preview_urls == [
        "https://contents-thumbnail2.fc2.com/w1280/storage.example/sample1.jpg",
        "https://contents-thumbnail2.fc2.com/w1280/storage.example/sample2.jpg",
    ]
    assert meta.rating == 5.0
    assert meta.raw["product_id"] == "4885918"


def test_fetch_fc2_metadata_uses_official_article_url(monkeypatch) -> None:
    detail_html = """
    <html>
      <head>
        <meta property="og:title" content="FC2-PPV-4885918 Official FC2 Title">
        <meta property="og:image" content="https://storage200000.contents.fc2.com/file/cover.jpg">
      </head>
      <body><div class="items_article_softDevice"><p>販売日 : 2026/04/23</p></div></body>
    </html>
    """
    calls: list[str] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args) -> None:
            del args

        async def get(self, url: str) -> httpx.Response:
            calls.append(url)
            return httpx.Response(200, request=httpx.Request("GET", url), text=detail_html)

    monkeypatch.setattr(providers_module.httpx, "AsyncClient", FakeAsyncClient)

    meta = asyncio.run(fetch_fc2_metadata("FC2-PPV-4885918"))

    assert calls == ["https://adult.contents.fc2.com/article/4885918/"]
    assert meta.provider == "fc2"
    assert meta.title == "FC2-PPV-4885918 Official FC2 Title"
