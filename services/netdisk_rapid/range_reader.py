from __future__ import annotations

import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError

_CONTENT_RANGE_RE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", re.IGNORECASE)


class HttpRangeReader:
    def __init__(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        *,
        client: Any,
        allowed_hosts: set[str] | None = None,
        trusted_origins: set[tuple[str, str, int]] | None = None,
    ) -> None:
        self.url = url
        self.headers = dict(headers or {})
        self.client = client
        self.allowed_hosts = {host.rstrip(".").lower() for host in (allowed_hosts or set())}
        self.trusted_origins = {(scheme.lower(), host.rstrip(".").lower(), port) for scheme, host, port in (trusted_origins or set())}
        self.last_status_code: int | None = None
        self.last_headers: dict[str, str] = {}

    async def read_range(self, offset: int, length: int) -> bytes:
        if not isinstance(offset, int) or not isinstance(length, int) or isinstance(offset, bool) or isinstance(length, bool) or offset < 0 or length < 0:
            raise NetdiskRapidError("SOURCE_RANGE_INVALID", "offset and length must be non-negative")
        if length == 0:
            return b""
        source_origin = _validate_safe_source_url(
            self.url,
            allowed_hosts=self.allowed_hosts,
            trusted_origins=self.trusted_origins,
        )
        headers = dict(self.headers)
        headers["Range"] = f"bytes={offset}-{offset + length - 1}"
        response = await maybe_await(self.client.get(self.url, headers=headers, follow_redirects=False))
        self.last_status_code = response.status_code
        self.last_headers = {str(key): str(value) for key, value in dict(response.headers).items()}
        self._validate_response_url(response, source_origin=source_origin)
        self._raise_for_status(response.status_code)
        content = bytes(response.content)
        self._validate_content_range(offset, length, content)
        await maybe_await(response.raise_for_status())
        return content

    def _validate_response_url(self, response: Any, *, source_origin: tuple[str, str, int]) -> None:
        expected_origin = source_origin if self.allowed_hosts else None
        response_url = getattr(response, "url", None)
        if response_url is not None:
            _validate_safe_source_url(
                str(response_url),
                allowed_hosts=self.allowed_hosts,
                trusted_origins=self.trusted_origins,
                expected_origin=expected_origin,
            )
        status_code = getattr(response, "status_code", None)
        if not isinstance(status_code, int) or isinstance(status_code, bool):
            return
        if 300 <= status_code < 400:
            location = self.last_headers.get("Location") or self.last_headers.get("location")
            if location:
                _validate_safe_source_url(
                    urljoin(self.url, location),
                    allowed_hosts=self.allowed_hosts,
                    trusted_origins=self.trusted_origins,
                    expected_origin=expected_origin,
                )

    def _raise_for_status(self, status_code: int) -> None:
        if not isinstance(status_code, int) or isinstance(status_code, bool):
            raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", f"unexpected range status {status_code}")
        if status_code == 206:
            return
        code = {
            401: "SOURCE_LINK_AUTH_FAILED",
            403: "SOURCE_LINK_AUTH_FAILED",
            404: "SOURCE_LINK_NOT_FOUND",
            416: "SOURCE_RANGE_INVALID",
        }.get(status_code)
        if code is None:
            code = "SOURCE_RANGE_UPSTREAM_FAILED" if status_code >= 500 else "SOURCE_RANGE_UNAVAILABLE"
        raise NetdiskRapidError(code, f"unexpected range status {status_code}")

    def _validate_content_range(self, offset: int, length: int, content: bytes) -> None:
        raw = self.last_headers.get("Content-Range") or self.last_headers.get("content-range") or ""
        match = _CONTENT_RANGE_RE.fullmatch(raw.strip())
        if match is None:
            raise NetdiskRapidError("SOURCE_CONTENT_RANGE_INVALID", "missing or invalid Content-Range")
        start = int(match.group(1))
        end = int(match.group(2))
        if start != offset or end != offset + length - 1:
            raise NetdiskRapidError("SOURCE_CONTENT_RANGE_INVALID", "Content-Range does not match requested range")
        total = match.group(3)
        if total != "*" and end >= int(total):
            raise NetdiskRapidError("SOURCE_CONTENT_RANGE_INVALID", "Content-Range total does not include requested range")
        expected_len = end - start + 1
        content_len = self.last_headers.get("Content-Length") or self.last_headers.get("content-length")
        if content_len is not None:
            try:
                parsed_content_len = int(content_len)
            except (TypeError, ValueError) as exc:
                raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "Content-Length does not match Content-Range") from exc
            if parsed_content_len != expected_len:
                raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "Content-Length does not match Content-Range")
        if len(content) != expected_len:
            raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "response body length does not match requested range")


def _validate_safe_source_url(
    url: str,
    *,
    allowed_hosts: set[str] | None = None,
    trusted_origins: set[tuple[str, str, int]] | None = None,
    expected_origin: tuple[str, str, int] | None = None,
) -> tuple[str, str, int]:
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "source URL is not allowed") from exc
    if parsed.scheme not in {"http", "https"} or not host:
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "source URL is not allowed")
    lowered = host.rstrip(".").lower()
    origin = (parsed.scheme, lowered, port if port is not None else (443 if parsed.scheme == "https" else 80))
    strict_hosts = allowed_hosts or set()
    if strict_hosts:
        if lowered not in strict_hosts:
            raise NetdiskRapidError("SOURCE_URL_BLOCKED", "source URL host is not allowed")
        if expected_origin is not None and origin != expected_origin:
            raise NetdiskRapidError("SOURCE_URL_BLOCKED", "source URL origin is not allowed")
        return origin
    if origin in (trusted_origins or set()):
        return origin
    if lowered == "localhost" or lowered.endswith(".localhost"):
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "source URL host is not allowed")
    literal = _parse_literal_ip(lowered)
    if literal is not None:
        _reject_unsafe_address(literal)
        return origin
    for address in _resolve_host_addresses(lowered):
        _reject_unsafe_address(address)
    return origin


def _parse_literal_ip(host: str) -> ipaddress._BaseAddress | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        try:
            return ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            return None


def _resolve_host_addresses(host: str) -> tuple[ipaddress._BaseAddress, ...]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError:
        return ()
    addresses: list[ipaddress._BaseAddress] = []
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        try:
            addresses.append(ipaddress.ip_address(sockaddr[0]))
        except ValueError:
            continue
    return tuple(addresses)


def _reject_unsafe_address(address: ipaddress._BaseAddress) -> None:
    if address.is_private or address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast or address.is_reserved:
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "source URL host is not allowed")
