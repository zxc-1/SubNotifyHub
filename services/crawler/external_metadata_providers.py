from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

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


async def fetch_javdb_metadata(number: str, provider: str = "javdb") -> ExternalMetadata:
    raise RuntimeError(f"{provider} provider is not configured")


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
    actors = _field_container_links(soup, ("演員", "演员", "Actress", "Actor"))
    tags = [_clean_text(a.get_text(" ", strip=True)) for a in soup.select(".genre a, a.genre") if _clean_text(a.get_text(" ", strip=True))]
    return ExternalMetadata(
        number=number0,
        provider="javbus",
        provider_url=provider_url,
        title=title,
        release_date=_field_container_text(soup, ("發行日期", "发行日期", "Release Date")),
        studio=_field_container_text(soup, ("製作商", "制作商", "Studio")),
        actors=actors,
        tags=list(dict.fromkeys(tags)),
        cover_url=cover_url,
        preview_urls=_preview_urls(soup, base_url=base_url),
        sample_video_url=_sample_video_url(soup, base_url=base_url),
    )


async def fetch_javbus_metadata(number: str, provider: str = "javbus") -> ExternalMetadata:
    number0 = str(number or "").strip().upper()
    if not number0:
        raise ValueError("missing_number")
    base_url = "https://www.javbus.com"
    url = f"{base_url}/{number0}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), follow_redirects=True, headers=headers) as client:
        try:
            response = await client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(str(exc) or type(exc).__name__) from exc
    return _parse_javbus_metadata_html(number0, response.text, base_url=base_url)


async def fetch_fc2_metadata(number: str, provider: str = "fc2") -> ExternalMetadata:
    raise RuntimeError(f"{provider} provider is not configured")
