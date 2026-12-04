"""Strict HDHive and re0 URL identity."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

HOSTS = frozenset({"re0.me", "hdhive.com"})
_DETAIL = re.compile(r"/(movie|tv|resource)/([A-Za-z0-9_-]{1,160})\Z")
_TOKEN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class HDHiveURL:
    url: str
    kind: str
    slug: str


def parse_hdhive_url(raw: str) -> HDHiveURL | None:
    try:
        target = urlsplit(raw.strip())
        if target.scheme not in {"https", "http"} or target.netloc.lower() not in HOSTS or target.query or target.fragment:
            return None
        if match := _DETAIL.fullmatch(target.path):
            return HDHiveURL(urlunsplit((target.scheme, target.netloc.lower(), target.path, "", "")), match[1], match[2])
    except ValueError:
        return None
    return None


def extract_hdhive_url(text: str) -> str | None:
    for match in _TOKEN.finditer(str(text or "")):
        token = match.group().rstrip(")]}.,;!?，。；）】")
        if detail := parse_hdhive_url(token.partition("?")[0].partition("#")[0]):
            return detail.url
    return None


def is_hdhive_url(url: str) -> bool:
    return parse_hdhive_url(str(url or "")) is not None
