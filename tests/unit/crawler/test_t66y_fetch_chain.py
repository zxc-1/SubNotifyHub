from __future__ import annotations

import time

import pytest

from crawler.plugins import t66y as t66y_module
from crawler.plugins.t66y import T66yPlugin


class _FakePageService:
    def __init__(self) -> None:
        self.requests: list[object] = []

    async def open(self, request):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        return type(
            "_Snapshot",
            (),
            {
                "ok": True,
                "mode": "http",
                "page_state": "success",
                "status": 200,
                "html": "<html><body>ok-from-web-access</body></html>",
                "final_url": request.url,
                "metadata": {
                    "fetcher": "web_access",
                    "chain": "web_access",
                    "fallback": False,
                    "fallback_reason": "",
                    "session_key": request.session_key,
                    "requested_mode": "auto",
                },
                "errors": [],
            },
        )()


@pytest.mark.asyncio
async def test_t66y_get_html_routes_site_and_rmdown_urls_with_correct_purpose(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakePageService()
    monkeypatch.setattr(t66y_module, "get_or_create_page_service", lambda ctx: service)
    plugin = T66yPlugin({"t66y_base_url": "https://t66y.com"})

    await plugin._get_html("https://t66y.com/thread0806.php?fid=26&page=1", referer="https://t66y.com/index.php")
    await plugin._get_html("https://t66y.com/htm_data/2605/26/7261777.html", referer="https://t66y.com/thread0806.php?fid=26&page=1")
    await plugin._get_html(
        "https://www.rmdown.com/link.php?hash=2626cf787f0e1e33904883c1345b67354ec47f89058",
        referer="https://t66y.com/htm_data/2605/26/7261777.html",
    )
    await plugin._get_html(
        "https://rmdown.com/download.php?action=magnet&ref=2626cf787f0e1e33904883c1345b67354ec47f89058&reff=5e9780f9|7763d5be|707f2fa5",
        referer="https://www.rmdown.com/link.php?hash=2626cf787f0e1e33904883c1345b67354ec47f89058",
    )

    assert [request.purpose for request in service.requests] == ["list", "detail", "page", "page"]
    assert [request.session_key for request in service.requests] == [
        "t66y:t66y.com",
        "t66y:t66y.com",
        "t66y:www.rmdown.com",
        "t66y:rmdown.com",
    ]


def test_t66y_extract_list_entries_for_day_skips_old_notice_threads() -> None:
    plugin = T66yPlugin({"t66y_base_url": "https://t66y.com"})
    html = """
    <html><body><table>
      <tr class="tr3 t_one tac">
        <td><span class="b sred">3.3K</span></td>
        <td class="tal">
          <h3><a href="/htm_data/0612/9/5877.html" id="t5877" style="color:red" target="_blank"><b>
            ** 草榴官方客戶端 &amp; 免翻地址 &amp; 永久域名 ** 请加入收藏夾（2025.01.16更新）
          </b></a></h3>
        </td>
        <td>
          <a class="bl" href="/thread0806.php?fid=2&amp;search=62">vonder</a>
          <div class="f12"><span data-timestamp="1166293905s" title="2006-12-17 02:31">19  年前</span></div>
        </td>
        <td>8874</td>
        <td>--</td>
        <td><a class="f10" data-timestamp="1779031135" href="/read.php?tid=5877&amp;page=e&amp;fpage=1#a"> 05-17 23:18 </a><br/>Han正航</td>
      </tr>
      <tr class="tr3 t_one tac">
        <td>.::</td>
        <td class="tal">
          <h3><a href="/htm_data/2605/2/7263425.html" id="t7263425" target="_blank">
            [HD/5.85G] FC2 4803448 本日迄！初回限定セール【本編顔出し/無修正】清楚黒髪JD巨根挿入で痙攣挿入
          </a></h3>
        </td>
        <td>
          <a class="bl" href="/thread0806.php?fid=2&amp;search=602661">妙谛传心</a>
          <div class="f12"><span class="s5" data-timestamp="1779024800s" title="昨天 21:33">1  天前</span></div>
        </td>
        <td>1</td>
        <td>332</td>
        <td><a class="f10" data-timestamp="1779026290" href="/read.php?tid=7263425&amp;page=e&amp;fpage=1#a"> 05-17 21:58 </a><br/>chubby_y</td>
      </tr>
    </table></body></html>
    """

    entries = plugin._extract_list_entries_for_day(html, "2026-05-17")

    assert entries == [
        {
            "url": "https://t66y.com/htm_data/2605/2/7263425.html",
            "title": "[HD/5.85G] FC2 4803448 本日迄！初回限定セール【本編顔出し/無修正】清楚黒髪JD巨根挿入で痙攣挿入",
        }
    ]


def test_t66y_extract_list_entries_uses_site_timezone_for_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(time, "tzset"):
        time.tzset()

    plugin = T66yPlugin({"t66y_base_url": "https://t66y.com"})
    html = """
    <html><body><table>
      <tr class="tr3 t_one tac">
        <td>.::</td>
        <td class="tal">
          <h3><a href="/htm_data/2605/26/early.html" id="t7263000" target="_blank">
            early morning post
          </a></h3>
        </td>
        <td>
          <a class="bl" href="/thread0806.php?fid=26&amp;search=1">author</a>
          <div class="f12"><span class="s5" data-timestamp="1778949000s" title="2026-05-17 00:30">刚刚</span></div>
        </td>
        <td>1</td>
        <td>2</td>
        <td><a class="f10" data-timestamp="1778949300" href="/read.php?tid=7263000&amp;page=e&amp;fpage=1#a"> 05-17 00:35 </a><br/>reply</td>
      </tr>
    </table></body></html>
    """

    try:
        entries = plugin._extract_list_entries_for_day(html, "2026-05-17")
    finally:
        monkeypatch.delenv("TZ", raising=False)
        if hasattr(time, "tzset"):
            time.tzset()

    assert entries == [{"url": "https://t66y.com/htm_data/2605/26/early.html", "title": "early morning post"}]
