"""Pair each Telegram message link with its local title and access hint."""

import re
from datetime import datetime
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from services.media_workflows.search.cloud_patterns import matches_cloud_pattern

_LINK = re.compile(r"(?:https?://|magnet:\?)[^\s<>\"']+", re.I)
_PASSWORD = re.compile(r"(?:提取码|访问码|密码|pwd|password)\s*[:：=]\s*([A-Za-z0-9]{2,24})", re.I)
_LABEL = re.compile(r"^(?:点击)?(?:资源(?:链接)?|分享(?:链接)?|链接|网盘|磁力(?:链接)?|magnet|link|download|115|夸克|百度|下载|地址)\s*[:：]?\s*$", re.I)

_TRAILING_PUNCTUATION = "，。；）】）》,;)]}"
_TITLE_EDGES = " #\t:：|•·-[]【】()（）"


def _link(value: str) -> str:
    return value.rstrip(_TRAILING_PUNCTUATION)


def _timestamp(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return int(parsed.timestamp() * 1000) if parsed.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _line_title(line: str) -> str:
    title = _PASSWORD.sub("", _LINK.sub("", line)).strip(_TITLE_EDGES)
    return title if not _LABEL.fullmatch(title) else ""


def parse_tg_resources(lines: tuple[tuple[str, tuple[str, ...]], ...], *, cloud_patterns: dict[str, str] | None = None) -> list[dict]:
    resources = []
    current = ""
    for line, hrefs in lines:
        raw_links = tuple(_link(url.group()) for url in _LINK.finditer(line))
        title = _line_title(line)
        password = _PASSWORD.search(line)
        urls = tuple(dict.fromkeys((*hrefs, *raw_links)))
        if not urls:
            if password and resources:
                if not resources[-1]["password"]:
                    resources[-1]["password"] = password[1]
            if title:
                current = title
            continue
        if title:
            current = title
        for url in urls:
            if urlsplit(url).scheme in {"https", "http", "magnet"} and matches_cloud_pattern(url, cloud_patterns or {}):
                resources.append({"title": current, "url": url, "password": password[1] if password else None})
    return resources


def resources_without_entity_offsets(text: str, links: tuple[str, ...], *, cloud_patterns: dict[str, str] | None = None) -> list[dict]:
    lines = tuple((line, ()) for line in text.splitlines())
    resources = parse_tg_resources(lines, cloud_patterns=cloud_patterns)
    visible = {row["url"] for row in resources}
    detached = tuple(dict.fromkeys(url for url in links if url not in visible))
    if detached:
        titles = {title for line, _ in lines if (title := _line_title(line))}
        heading = titles.pop() if len(titles) == 1 else ""
        resources.extend(parse_tg_resources(((heading, detached),), cloud_patterns=cloud_patterns))
    return resources


def telegram_entity_lines(text: str, entities: list[tuple[int, int, str]]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Attach each hidden URL at its UTF-16 span, including adjacent linked titles."""
    encoded = text.encode("utf-16-le")
    cursor = 0
    lines = []
    for offset, length, url in sorted(entities, key=lambda item: item[0]):
        start, end = 2 * offset, 2 * (offset + length)
        if not cursor <= start < end <= len(encoded):
            continue
        try:
            before = encoded[cursor:start].decode("utf-16-le")
            label = encoded[start:end].decode("utf-16-le").strip()
        except UnicodeDecodeError:
            # A boundary inside a surrogate pair cannot identify a title.
            continue
        cursor = end
        prefix, _, nearby = before.replace("\r\n", "\n").replace("\r", "\n").rpartition("\n")
        lines.extend((line, ()) for line in prefix.splitlines())
        title = nearby.strip(_TITLE_EDGES)
        if label and not _LINK.fullmatch(label) and not _LABEL.fullmatch(label):
            title = (title + " " + label).strip()
        lines.append((title, (url,)))
    lines.extend((line, ()) for line in encoded[cursor:].decode("utf-16-le").splitlines())
    return tuple(lines)


class _HtmlLines:
    """Flatten message HTML into visible lines with the links each line carries."""

    def __init__(self) -> None:
        self.output: list[tuple[str, tuple[str, ...]]] = []
        self.text: list[str] = []
        self.links: list[str] = []

    def flush(self) -> None:
        if self.text or self.links:
            self.output.append(("".join(self.text), tuple(self.links)))
            self.text.clear()
            self.links.clear()

    def anchor(self, child: Tag) -> None:
        href = child.get("href")
        if isinstance(href, str):
            self.links.append(href)
        label = child.get_text()
        if label and not _LINK.fullmatch(label) and not _LABEL.fullmatch(label):
            self.text.append(label)

    def walk(self, node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                for index, part in enumerate(str(child).splitlines()):
                    if index:
                        self.flush()
                    self.text.append(part)
            elif isinstance(child, Tag):
                if child.name == "br":
                    self.flush()
                elif child.name == "a":
                    self.anchor(child)
                elif child.name in {"p", "div"}:
                    self.flush()
                    self.walk(child)
                    self.flush()
                else:
                    self.walk(child)


def _html_lines(container: Tag) -> tuple[tuple[str, tuple[str, ...]], ...]:
    lines = _HtmlLines()
    lines.walk(container)
    lines.flush()
    return tuple(lines.output)


def parse_tg_messages(html: str | bytes, channel_id: str, *, cloud_patterns: dict[str, str] | None = None) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    messages = []
    for post in soup.select(".tgme_widget_message[data-post]"):
        identifier = str(post["data-post"])
        channel, separator, message_id = identifier.rpartition("/")
        if not separator or not message_id.isdecimal() or channel.casefold() != channel_id.casefold():
            continue
        text = post.select_one(".tgme_widget_message_text")
        time = post.select_one("time[datetime]")
        messages.append(
            {
                "message_id": int(message_id),
                "published_at_ms": _timestamp(time["datetime"]) if time else None,
                "resources": parse_tg_resources(_html_lines(text), cloud_patterns=cloud_patterns) if text else [],
            }
        )
    return messages
