from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

try:
    from bs4 import BeautifulSoup  # type: ignore
except ImportError:  # pragma: no cover - optional dependency guard
    BeautifulSoup = None  # type: ignore

from typing import Protocol

from services.crawler.external_metadata import ExternalMetadata
from services.crawler.external_metadata_safety import sanitize_external_meta_url


class ExternalMetadataProvider(Protocol):
    async def __call__(self, number: str, provider: str = "javdb") -> ExternalMetadata: ...


JAVDB_BASE_URL = "https://javdb.com"
JAVBUS_BASE_URL = "https://www.javbus.com"
AVWIKI_BASE_URL = "https://av-wiki.net"
FC2_BASE_URL = "https://adult.contents.fc2.com"
_JAVDB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,ja;q=0.8,en;q=0.7",
}
_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}


def _normalize_number_key(value: Any) -> str:
    # 番号归一化：去空白/连字符后大写，用于精确匹配（SSIS-001 == ssis001）。
    return re.sub(r"[\s-]+", "", str(value or "")).upper()


def _fc2_article_id(number: Any) -> str:
    text = str(number or "").strip().upper()
    match = re.search(r"\bFC2[\s_-]*(?:PPV[\s_-]*)?(\d{5,9})\b", text)
    return match.group(1) if match else ""


def _javdb_detail_path_from_search(number: str, html: str) -> str:
    # javdb 搜索页 → 精确同番号的详情相对路径（/v/xxx）；无精确匹配返回空串，避免抓错片。
    _require_bs4()
    target = _normalize_number_key(number)
    if not target:
        return ""
    soup = BeautifulSoup(html or "", "html.parser")
    for anchor in soup.select("a[href^='/v/']"):
        href = _clean_text(anchor.get("href"))
        if not href:
            continue
        code_node = anchor.select_one(".video-title strong, strong")
        code = _normalize_number_key(code_node.get_text(" ", strip=True) if code_node else "")
        if code and code == target:
            return href
    return ""


def _avwiki_article_for_number(number: str, html: str) -> Any | None:
    _require_bs4()
    target = _normalize_number_key(number)
    if not target:
        return None
    soup = BeautifulSoup(html or "", "html.parser")
    for article in soup.select("article.archive-list, article"):
        if target in _normalize_number_key(article.get_text(" ", strip=True)):
            return article
        for anchor in article.select("a[href]"):
            if target in _normalize_number_key(anchor.get("href")):
                return article
    return None


def _avwiki_detail_from_search(number: str, html: str) -> str:
    article = _avwiki_article_for_number(number, html)
    if article is None:
        return ""
    read_more = article.select_one(".read-more a[href]")
    href = _clean_text(read_more.get("href") if read_more else "")
    if href:
        return href
    return f"{AVWIKI_BASE_URL}/{str(number or '').strip().lower()}/"


def _srcset_urls(value: Any, base_url: str, purpose: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for item in str(value or "").split(","):
        part = item.strip()
        if not part:
            continue
        bits = part.split()
        url = _safe_abs_url(bits[0], base_url, purpose)
        if not url:
            continue
        width = 0
        if len(bits) > 1 and bits[1].endswith("w"):
            try:
                width = int(bits[1][:-1])
            except ValueError:
                width = 0
        out.append((width, url))
    return out


def _avwiki_image_urls(article: Any, *, base_url: str) -> tuple[str, list[str]]:
    urls: list[tuple[int, str]] = []
    for img in article.select("img"):
        srcset_urls = _srcset_urls(img.get("data-srcset") or img.get("srcset"), base_url, "coverUrl")
        if srcset_urls:
            urls.extend(srcset_urls)
            continue
        for attr in ("data-src", "src"):
            url = _safe_abs_url(img.get(attr), base_url, "coverUrl")
            if url:
                urls.append((0, url))
    deduped: list[tuple[int, str]] = []
    seen: set[str] = set()
    for width, url in urls:
        if url in seen:
            continue
        seen.add(url)
        deduped.append((width, url))
    if not deduped:
        return "", []
    cover_url = max(deduped, key=lambda item: item[0])[1]
    preview_urls = [url for _width, url in deduped if url != cover_url]
    return cover_url, preview_urls


def _avwiki_source_url(article: Any) -> str:
    for anchor in article.select("a[href*='mgstage.com/product/product_detail/']"):
        href = _clean_text(anchor.get("href"))
        if href:
            return href
    return ""


def _avwiki_title(article: Any) -> str:
    title_node = article.select_one(".archive-header-title a[title], h2 a[title], img[alt]")
    if title_node is None:
        return ""
    return _clean_text(title_node.get("title") or title_node.get("alt") or title_node.get_text(" ", strip=True))


def _avwiki_actors(article: Any) -> list[str]:
    out: list[str] = []
    for anchor in article.select(".actress-name a, a[href*='/av-actress/']"):
        name = _clean_text(anchor.get_text(" ", strip=True))
        if name and name not in out:
            out.append(name)
    return out


def _avwiki_tags(article: Any) -> list[str]:
    out: list[str] = []
    for anchor in article.select("a[href*='/series-id-']"):
        tag = _clean_text(anchor.get_text(" ", strip=True))
        if tag and tag not in out:
            out.append(tag)
    return out


def _parse_avwiki_search_html(number: str, html: str, *, base_url: str = AVWIKI_BASE_URL) -> ExternalMetadata:
    article = _avwiki_article_for_number(number, html)
    if article is None:
        raise LookupError("not_found")
    number0 = str(number or "").strip().upper()
    source_url = _avwiki_source_url(article)
    provider_url = _safe_abs_url(_avwiki_detail_from_search(number0, html), base_url, "providerUrl")
    cover_url, preview_urls = _avwiki_image_urls(article, base_url=base_url)
    time_node = article.select_one("time[datetime]")
    release_date = _clean_text(time_node.get("datetime") if time_node else "")
    return ExternalMetadata(
        number=number0,
        provider="avwiki",
        provider_url=provider_url,
        title=_avwiki_title(article),
        release_date=release_date,
        studio="MGS" if "mgstage.com" in source_url.lower() else "",
        actors=_avwiki_actors(article),
        tags=_avwiki_tags(article),
        cover_url=cover_url,
        preview_urls=preview_urls,
        raw={"source_url": source_url} if source_url else {},
    )


def _javdb_panel_value_text(soup: Any, labels: tuple[str, ...]) -> str:
    for block in soup.select(".movie-panel-info .panel-block, .panel-block"):
        strong = block.find("strong")
        header = _clean_text(strong.get_text(" ", strip=True) if strong else "")
        if not any(label in header for label in labels):
            continue
        value = block.select_one(".value")
        if value is None:
            continue
        return _clean_text(value.get_text(" ", strip=True))
    return ""


def _javdb_panel_value_links(soup: Any, labels: tuple[str, ...]) -> list[str]:
    for block in soup.select(".movie-panel-info .panel-block, .panel-block"):
        strong = block.find("strong")
        header = _clean_text(strong.get_text(" ", strip=True) if strong else "")
        if not any(label in header for label in labels):
            continue
        value = block.select_one(".value")
        if value is None:
            continue
        return [_clean_text(a.get_text(" ", strip=True)) for a in value.find_all("a") if _clean_text(a.get_text(" ", strip=True))]
    return []


def _javdb_rating(soup: Any) -> float | None:
    text = _javdb_panel_value_text(soup, ("評分", "评分", "Rating"))
    match = re.search(r"(\d+(?:\.\d+)?)", text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


_IMAGE_PATH_RE = re.compile(r"\.(?:jpe?g|png|webp|gif)$", re.IGNORECASE)


def _javdb_preview_urls(soup: Any, *, base_url: str) -> list[str]:
    # .tile-images 是页面下方的「相关影片」，链到 /v/xxx；预览区里还有预告片锚点 #preview-video，都不是图。
    urls: list[str] = []
    for node in soup.select(".preview-images a"):
        for attr in ("href", "data-src"):
            url = _safe_abs_url(node.get(attr), base_url, "previewUrls")
            if url and _IMAGE_PATH_RE.search(urlsplit(url).path) and url not in urls:
                urls.append(url)
                break
    return urls


def _parse_javdb_metadata_html(number: str, html: str, *, base_url: str = JAVDB_BASE_URL) -> ExternalMetadata:
    _require_bs4()
    soup = BeautifulSoup(html or "", "html.parser")
    number0 = str(number or "").strip().upper()
    canonical = _first_attr(soup, ('link[rel="canonical"]', 'meta[property="og:url"]'), ("href", "content"), base_url=base_url, purpose="providerUrl")
    title_node = soup.select_one("h2.title .current-title, h2.title strong.current-title, .current-title")
    title = _clean_text(title_node.get_text(" ", strip=True) if title_node else "")
    cover_url = _first_attr(
        soup,
        (".column-video-cover img", ".video-cover img", 'meta[property="og:image"]'),
        ("src", "data-src", "content"),
        base_url=base_url,
        purpose="coverUrl",
    )
    return ExternalMetadata(
        number=number0,
        provider="javdb",
        provider_url=canonical,
        title=title,
        release_date=_javdb_panel_value_text(soup, ("日期", "Released Date", "Release Date")),
        studio=_javdb_panel_value_text(soup, ("片商", "賣家", "卖家", "Maker")),
        actors=_javdb_panel_value_links(soup, ("演員", "演员", "Actor")),
        tags=list(dict.fromkeys(_javdb_panel_value_links(soup, ("類別", "类别", "Tags")))),
        cover_url=cover_url,
        preview_urls=_javdb_preview_urls(soup, base_url=base_url),
        rating=_javdb_rating(soup),
    )


def _json_ld_product(soup: Any) -> dict[str, Any]:
    for node in soup.select('script[type="application/ld+json"]'):
        text = node.get_text(" ", strip=True)
        if not text:
            continue
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            continue
        candidates = data if isinstance(data, list) else [data]
        for item in candidates:
            if isinstance(item, dict) and str(item.get("@type") or "").lower() == "product":
                return item
    return {}


def _meta_content(soup: Any, selector: str) -> str:
    node = soup.select_one(selector)
    return _clean_text(node.get("content") if node else "")


def _fc2_release_date(soup: Any) -> str:
    text = soup.get_text("\n", strip=True)
    match = re.search(r"販売日\s*[:：]\s*(\d{4})/(\d{1,2})/(\d{1,2})", text)
    if not match:
        return ""
    year, month, day = match.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def _fc2_tags(soup: Any) -> list[str]:
    out: list[str] = []
    for anchor in soup.select(".items_article_TagArea a.tag, a.tagTag[data-tag]"):
        tag = _clean_text(anchor.get("data-tag") or anchor.get_text(" ", strip=True))
        if tag and tag not in out:
            out.append(tag)
    return out


def _fc2_studio(soup: Any, product: dict[str, Any]) -> str:
    seller = soup.select_one(".items_comment_sellerBox h4 a[href*='/users/']")
    if seller is not None:
        text = _clean_text(seller.get_text(" ", strip=True))
        if text:
            return text
    brand = product.get("brand")
    if isinstance(brand, dict):
        return _clean_text(brand.get("name") or "")
    return ""


def _fc2_preview_urls(soup: Any, *, base_url: str) -> list[str]:
    urls: list[str] = []
    for node in soup.select(".items_article_SampleImagesArea a[href], a[data-image-slideshow][href]"):
        url = _safe_abs_url(node.get("href"), base_url, "previewUrls")
        if url and url not in urls:
            urls.append(url)
    return urls


def _fc2_rating(product: dict[str, Any]) -> float | None:
    rating = product.get("aggregateRating")
    if isinstance(rating, dict):
        value = rating.get("ratingValue")
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    return None


def _fc2_product_id(soup: Any, product: dict[str, Any], fallback: str) -> str:
    for key in ("productID", "sku"):
        value = _clean_text(product.get(key))
        if value:
            return value
    text = soup.get_text("\n", strip=True)
    match = re.search(r"商品ID\s*[:：]\s*FC2\s*PPV\s*(\d{5,9})", text, re.IGNORECASE)
    return match.group(1) if match else fallback


def _parse_fc2_metadata_html(number: str, html: str, *, base_url: str = FC2_BASE_URL) -> ExternalMetadata:
    _require_bs4()
    soup = BeautifulSoup(html or "", "html.parser")
    article_id = _fc2_article_id(number)
    provider_url = _safe_abs_url(f"/article/{article_id}/", FC2_BASE_URL, "providerUrl") if article_id else _safe_abs_url(base_url, FC2_BASE_URL, "providerUrl")
    product = _json_ld_product(soup)
    title = _meta_content(soup, 'meta[property="og:title"]') or _clean_text(product.get("name") or "")
    description = (
        _meta_content(soup, 'meta[property="og:description"]')
        or _meta_content(soup, 'meta[name="description"]')
        or _clean_text(product.get("description") or "")
    )
    image = product.get("image")
    image_url = _clean_text(image.get("url")) if isinstance(image, dict) else ""
    cover_url = _meta_content(soup, 'meta[property="og:image"]') or image_url
    return ExternalMetadata(
        number=str(number or "").strip().upper(),
        provider="fc2",
        provider_url=provider_url,
        title=title,
        release_date=_fc2_release_date(soup),
        studio=_fc2_studio(soup, product),
        tags=_fc2_tags(soup),
        cover_url=_safe_abs_url(cover_url, base_url, "coverUrl"),
        preview_urls=_fc2_preview_urls(soup, base_url=base_url),
        summary=description,
        rating=_fc2_rating(product),
        raw={"product_id": _fc2_product_id(soup, product, article_id)} if article_id or product else {},
    )


async def fetch_javdb_metadata(number: str, provider: str = "javdb") -> ExternalMetadata:
    # javdb 无法像 javbus 用 /<番号> 直达：先搜番号定位详情页 /v/xxx，再抓详情页解析。
    # 站点有 Cloudflare 盾，裸 httpx 可能被 challenge（返回 403/JS 挑战页），届时按普通失败缓存。
    number0 = str(number or "").strip().upper()
    if not number0:
        raise ValueError("missing_number")
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), follow_redirects=True, headers=_JAVDB_HEADERS) as client:
        try:
            search = await client.get(f"{JAVDB_BASE_URL}/search", params={"q": number0, "f": "all"})
            search.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(str(exc) or type(exc).__name__) from exc
        detail_path = _javdb_detail_path_from_search(number0, search.text)
        if not detail_path:
            raise LookupError("not_found")
        try:
            detail = await client.get(urljoin(JAVDB_BASE_URL + "/", detail_path.lstrip("/")))
            detail.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(str(exc) or type(exc).__name__) from exc
    return _parse_javdb_metadata_html(number0, detail.text, base_url=JAVDB_BASE_URL)


def _require_bs4() -> None:
    if BeautifulSoup is None:
        raise RuntimeError("beautifulsoup4 is required for javbus provider")


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _safe_abs_url(value: Any, base_url: str, purpose: str) -> str:
    text = _clean_text(value)
    if not text:
        return ""
    return sanitize_external_meta_url(urljoin(base_url.rstrip("/") + "/", text), purpose)


def _first_attr(soup: Any, selectors: tuple[str, ...], attrs: tuple[str, ...], *, base_url: str, purpose: str) -> str:
    for selector in selectors:
        for node in soup.select(selector):
            for attr in attrs:
                value = node.get(attr)
                url = _safe_abs_url(value, base_url, purpose)
                if url:
                    return url
    return ""


def _field_container_text(soup: Any, labels: tuple[str, ...]) -> str:
    for p in soup.find_all(["p", "div"]):
        header = p.find(class_="header")
        header_text = _clean_text(header.get_text(" ", strip=True) if header else "")
        if not any(label in header_text for label in labels):
            continue
        if header is not None:
            header.extract()
        return _clean_text(p.get_text(" ", strip=True))
    return ""


def _field_container_links(soup: Any, labels: tuple[str, ...]) -> list[str]:
    for p in soup.find_all(["p", "div"]):
        header = p.find(class_="header")
        header_text = _clean_text(header.get_text(" ", strip=True) if header else "")
        if any(label in header_text for label in labels):
            return [_clean_text(a.get_text(" ", strip=True)) for a in p.find_all("a") if _clean_text(a.get_text(" ", strip=True))]
    return []


def _javbus_actors(soup: Any) -> list[str]:
    out = _field_container_links(soup, ("演員", "演员", "Actress", "Actor"))
    for node in soup.select(".star-name a, .star-box a[href*='/star/'], .idol-box a[href*='/star/'], a.avatar-box"):
        name = _clean_text(node.get_text(" ", strip=True))
        if name and name not in out:
            out.append(name)
    return out


def _preview_urls(soup: Any, *, base_url: str) -> list[str]:
    urls: list[str] = []
    for node in soup.select("a.sample-box, a.sample, .sample-box a, .sample a"):
        added = False
        for attr in ("href", "data-src"):
            url = _safe_abs_url(node.get(attr), base_url, "previewUrls")
            if url and url not in urls:
                urls.append(url)
                added = True
                break
        if added:
            continue
        img = node.find("img")
        if img is not None:
            for attr in ("src", "data-src"):
                url = _safe_abs_url(img.get(attr), base_url, "previewUrls")
                if url and url not in urls:
                    urls.append(url)
                    break
    return urls


def _sample_video_url(soup: Any, *, base_url: str) -> str:
    selectors = (
        "video source",
        "video",
        "[data-video]",
        "[data-sample-video]",
        "[data-mp4]",
        "[data-src]",
        "source",
    )
    for selector in selectors:
        for node in soup.select(selector):
            for attr in ("src", "data-video", "data-sample-video", "data-mp4", "data-src", "href"):
                url = _safe_abs_url(node.get(attr), base_url, "sampleVideoUrl")
                if url and (".mp4" in url.lower() or "video" in url.lower()):
                    return url
    return ""


def _parse_javbus_metadata_html(number: str, html: str, *, base_url: str = "https://www.javbus.com") -> ExternalMetadata:
    _require_bs4()
    soup = BeautifulSoup(html or "", "html.parser")
    number0 = str(number or "").strip().upper()
    canonical = _first_attr(soup, ('link[rel="canonical"]', 'meta[property="og:url"]'), ("href", "content"), base_url=base_url, purpose="providerUrl")
    provider_url = canonical or _safe_abs_url(f"/{number0}", base_url, "providerUrl")
    title_node = soup.select_one("h3")
    title = _clean_text(title_node.get_text(" ", strip=True) if title_node else "")
    if not title:
        title = _clean_text((soup.title.string if soup.title else "") or "")
    cover_url = _first_attr(
        soup,
        ("a.bigImage img", ".bigImage img", 'meta[property="og:image"]'),
        ("src", "data-src", "content"),
        base_url=base_url,
        purpose="coverUrl",
    )
    actors = _javbus_actors(soup)
    tags = [tag for tag in (_clean_text(a.get_text(" ", strip=True)) for a in soup.select(".genre a, a.genre")) if tag and tag not in actors]
    return ExternalMetadata(
        number=number0,
        provider="javbus",
        provider_url=provider_url,
        title=title,
        release_date=_field_container_text(soup, ("發行日期", "发行日期", "Release Date")),
        runtime=_field_container_text(soup, ("長度", "长度", "Length", "Runtime")),
        director=_field_container_text(soup, ("導演", "导演", "Director")),
        studio=_field_container_text(soup, ("製作商", "制作商", "Studio")),
        label=_field_container_text(soup, ("發行商", "发行商", "Label", "Publisher")),
        series=_field_container_text(soup, ("系列", "Series")),
        actors=actors,
        tags=list(dict.fromkeys(tags)),
        cover_url=cover_url,
        preview_urls=_preview_urls(soup, base_url=base_url),
        sample_video_url=_sample_video_url(soup, base_url=base_url),
    )


def _is_javbus_age_verification_page(html: str) -> bool:
    text = str(html or "")
    lower = text.lower()
    return "age verification javbus" in lower or 'id="ageverify"' in lower or "doc/driver-verify" in lower


def _javbus_age_verify_target(response: httpx.Response, *, original_url: str, base_url: str) -> str:
    current_url = str(response.url or original_url)
    parsed = urlsplit(current_url)
    if parsed.path.rstrip("/") == "/doc/driver-verify":
        referer = (parse_qs(parsed.query).get("referer") or [""])[0]
        if referer and urlsplit(referer).netloc == urlsplit(base_url).netloc:
            return referer
    return current_url or original_url


async def _confirm_javbus_age_if_needed(client: httpx.AsyncClient, response: httpx.Response, *, original_url: str, base_url: str) -> httpx.Response:
    if not _is_javbus_age_verification_page(response.text):
        return response
    target_url = _javbus_age_verify_target(response, original_url=original_url, base_url=base_url)
    confirmed = await client.post(
        target_url,
        data={"Submit": "確認"},
        headers={"Origin": base_url, "Referer": str(response.url or target_url)},
    )
    confirmed.raise_for_status()
    if not _is_javbus_age_verification_page(confirmed.text):
        return confirmed
    retry = await client.get(original_url)
    retry.raise_for_status()
    return retry


async def fetch_javbus_metadata(number: str, provider: str = "javbus") -> ExternalMetadata:
    number0 = str(number or "").strip().upper()
    if not number0:
        raise ValueError("missing_number")
    base_url = JAVBUS_BASE_URL
    url = f"{base_url}/{number0}"
    headers = dict(_BROWSER_HEADERS)
    headers["Accept-Language"] = "zh-CN,zh;q=0.9,ja;q=0.8,en;q=0.7"
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), follow_redirects=True, headers=headers) as client:
        try:
            response = await client.get(url)
            response.raise_for_status()
            response = await _confirm_javbus_age_if_needed(client, response, original_url=url, base_url=base_url)
        except httpx.HTTPError as exc:
            raise RuntimeError(str(exc) or type(exc).__name__) from exc
    return _parse_javbus_metadata_html(number0, response.text, base_url=base_url)


async def fetch_avwiki_metadata(number: str, provider: str = "avwiki") -> ExternalMetadata:
    del provider
    number0 = str(number or "").strip().upper()
    if not number0:
        raise ValueError("missing_number")
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), follow_redirects=True, headers=_BROWSER_HEADERS) as client:
        try:
            response = await client.get(AVWIKI_BASE_URL, params={"s": number0})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(str(exc) or type(exc).__name__) from exc
    return _parse_avwiki_search_html(number0, response.text, base_url=AVWIKI_BASE_URL)


async def fetch_fc2_metadata(number: str, provider: str = "fc2") -> ExternalMetadata:
    del provider
    number0 = str(number or "").strip().upper()
    article_id = _fc2_article_id(number0)
    if not article_id:
        raise ValueError("missing_number")
    url = f"{FC2_BASE_URL}/article/{article_id}/"
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), follow_redirects=True, headers=_BROWSER_HEADERS) as client:
        try:
            response = await client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(str(exc) or type(exc).__name__) from exc
    return _parse_fc2_metadata_html(number0, response.text, base_url=url)
