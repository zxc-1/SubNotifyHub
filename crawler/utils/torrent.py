"""Minimal .torrent (bencode) utilities.

We only need the infohash to build a magnet link.

No external deps, compatible with pure-Python runtime.
"""

from __future__ import annotations

import hashlib
from typing import Any, Tuple


class BencodeError(ValueError):
    pass


class _BencodeDecoder:
    def __init__(self, data: bytes):
        self.buf = bytes(data)
        self.n = len(self.buf)
        self.i = 0

    def parse(self) -> Any:
        if self.i >= self.n:
            raise BencodeError("unexpected EOF")
        token = self.buf[self.i : self.i + 1]
        if token == b"i":
            return self._parse_int()
        if token == b"l":
            return self._parse_list()
        if token == b"d":
            return self._parse_dict()
        if token.isdigit():
            return self._parse_bytes()
        raise BencodeError(f"invalid token at {self.i}: {token!r}")

    def _parse_int(self) -> int:
        self.i += 1
        end = self.buf.find(b"e", self.i)
        if end < 0:
            raise BencodeError("unterminated int")
        raw = self.buf[self.i : end]
        self.i = end + 1
        try:
            return int(raw)
        except Exception as e:
            raise BencodeError(f"invalid int: {raw!r}") from e

    def _parse_list(self) -> list[Any]:
        self.i += 1
        out = []
        while not self._consume_end_marker():
            out.append(self.parse())
        return out

    def _parse_dict(self) -> dict[Any, Any]:
        self.i += 1
        out = {}
        while not self._consume_end_marker():
            key = self.parse()
            out[key] = self.parse()
        return out

    def _consume_end_marker(self) -> bool:
        if self.i >= self.n:
            raise BencodeError("unterminated list/dict")
        if self.buf[self.i : self.i + 1] != b"e":
            return False
        self.i += 1
        return True

    def _parse_bytes(self) -> bytes:
        colon = self.buf.find(b":", self.i)
        if colon < 0:
            raise BencodeError("invalid string length")
        try:
            length = int(self.buf[self.i : colon])
        except Exception as e:
            raise BencodeError("invalid string length") from e
        self.i = colon + 1
        if self.i + length > self.n:
            raise BencodeError("truncated string")
        value = self.buf[self.i : self.i + length]
        self.i += length
        return value


def bdecode(data: bytes) -> Any:
    """Decode bencoded bytes."""
    if not isinstance(data, (bytes, bytearray)):
        raise BencodeError("bdecode expects bytes")
    return _BencodeDecoder(bytes(data)).parse()


def bencode(x: Any) -> bytes:
    """Encode python types into bencode."""

    if isinstance(x, bool):
        # bool is subclass of int; treat explicitly to avoid surprises.
        x = int(x)
    if isinstance(x, int):
        return b"i" + str(x).encode("ascii") + b"e"
    if isinstance(x, (bytes, bytearray)):
        b = bytes(x)
        return str(len(b)).encode("ascii") + b":" + b
    if isinstance(x, str):
        return bencode(x.encode("utf-8"))
    if isinstance(x, (list, tuple)):
        return b"l" + b"".join(bencode(i) for i in x) + b"e"
    if isinstance(x, dict):
        # keys must be bytes; sort lexicographically
        items: list[Tuple[bytes, Any]] = []
        for k, v in x.items():
            if isinstance(k, str):
                kb = k.encode("utf-8")
            elif isinstance(k, (bytes, bytearray)):
                kb = bytes(k)
            else:
                raise BencodeError(f"dict key must be bytes/str, got {type(k)}")
            items.append((kb, v))
        items.sort(key=lambda kv: kv[0])
        out = [b"d"]
        for k, v in items:
            out.append(bencode(k))
            out.append(bencode(v))
        out.append(b"e")
        return b"".join(out)

    raise BencodeError(f"unsupported type: {type(x)}")


def infohash_from_torrent_bytes(data: bytes) -> str:
    """Compute hex infohash from a .torrent file."""

    obj = bdecode(data)
    if not isinstance(obj, dict):
        raise BencodeError("torrent root is not a dict")

    info = None
    if b"info" in obj:
        info = obj[b"info"]
    elif "info" in obj:
        info = obj["info"]
    if not isinstance(info, dict):
        raise BencodeError("torrent has no info dict")

    h = hashlib.sha1(bencode(info)).hexdigest()
    return h


def magnet_from_infohash(infohash_hex: str) -> str:
    h = (infohash_hex or "").strip().lower()
    if not h:
        return ""
    return f"magnet:?xt=urn:btih:{h}"
