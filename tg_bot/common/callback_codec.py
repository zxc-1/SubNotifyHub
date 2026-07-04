"""Tiny callback_data codec.

Goal: provide a single place to pack/unpack callback_data payloads.

Design constraints:
- Backward compatible: existing code may still use raw strings.
- Human-readable: prefix:path? style by default.
- Length-aware: avoids overly verbose JSON.

Format (recommended):
    <prefix><op>:k=v&k2=v2
Example:
    "H:toggle:tokp:10"  # legacy (still supported)
    "H:toggle?token=tokp&idx=10"  # new

This module does *not* enforce a single format; it just provides helpers.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Dict, Tuple
from urllib.parse import parse_qs, urlencode

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

from ..storage.tables import callback_tokens

biz = get_biz_logger(__name__)

_WARN_GENERIC = "⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。"


# In-memory fallback token store (used when sqlite is unavailable/read-only).
_MEM_TOKENS: Dict[str, Tuple[float, dict]] = {}  # token -> (exp_ts, payload)
_MEM_MAX = 5000
# M5: guard all compound read/modify sequences on _MEM_TOKENS. Re-entrant because
# _put_payload/_get_payload call _mem_cleanup while already holding the lock.
_MEM_LOCK = threading.RLock()


def _mem_cleanup(now: float) -> None:
    try:
        with _MEM_LOCK:
            # remove expired
            expired = [k for k, (exp, _) in _MEM_TOKENS.items() if exp and exp <= now]
            for k in expired[:2000]:
                _MEM_TOKENS.pop(k, None)
            # cap size (drop oldest by exp_ts)
            if len(_MEM_TOKENS) > _MEM_MAX:
                items = sorted(_MEM_TOKENS.items(), key=lambda kv: kv[1][0])
                for k, _ in items[: max(0, len(_MEM_TOKENS) - _MEM_MAX)]:
                    _MEM_TOKENS.pop(k, None)
    except Exception as e:
        biz.warn_once(_WARN_GENERIC, key="callback_codec:mem_cleanup_failed", exc=e)
        pass


def _token_ttl_sec() -> int:
    try:
        return int(get_settings().TG_CALLBACK_TOKEN_TTL_SEC)
    except Exception as e:
        biz.warn_once(_WARN_GENERIC, key="callback_codec:token_ttl_failed", exc=e)
        return 3600


def _put_payload(payload: dict) -> str:
    ttl = _token_ttl_sec()
    try:
        return callback_tokens.put_payload(payload, ttl_sec=ttl)
    except Exception as e:
        # sqlite unavailable -> fallback to in-memory token
        biz.warn_once(_WARN_GENERIC, key="callback_codec:put_payload_failed", exc=e)
        import time
        import uuid

        now = time.time()
        with _MEM_LOCK:
            _mem_cleanup(now)
            tok = uuid.uuid4().hex[:10]
            _MEM_TOKENS[tok] = (now + float(ttl), payload)
        return tok


def _get_payload(tok: str) -> dict | None:
    try:
        d = callback_tokens.get_payload(tok)
        if isinstance(d, dict):
            return d
    except Exception as e:
        biz.warn_once(_WARN_GENERIC, key="callback_codec:get_payload_failed", exc=e)
        pass
    # fallback in-memory
    try:
        import time

        now = time.time()
        with _MEM_LOCK:
            _mem_cleanup(now)
            row = _MEM_TOKENS.get(str(tok))
            if not row:
                return None
            exp, payload = row
            if exp and exp <= now:
                _MEM_TOKENS.pop(str(tok), None)
                return None
            return payload if isinstance(payload, dict) else None
    except Exception as e:
        biz.warn_once(_WARN_GENERIC, key="callback_codec:get_payload_mem_failed", exc=e)
        return None


@dataclass(frozen=True)
class Decoded:
    raw: str
    prefix: str
    op: str
    params: Dict[str, str]


def pack(prefix: str, op: str, params: Dict[str, str] | None = None, *, sep: str = "?") -> str:
    """Pack callback_data with length fallback.

    Default format: <prefix><op>?k=v&...
    If the encoded string exceeds Settings.TG_CALLBACK_MAX_LEN, we store the full
    payload into sqlite (tg_callback_token) and return a short token form:
        <prefix><op>?v=2&tok=<token>
    """
    pfx = str(prefix or "")
    operation = str(op or "")
    ps = dict(params or {})

    # If no params, keep legacy raw form (no '?v=1'), for backward compatibility.
    if not ps:
        return f"{pfx}{operation}"

    # versioning (v=1 default)
    ps.setdefault("v", "1")

    # stable order for testability
    qs = urlencode([(k, str(v)) for k, v in sorted(ps.items())], doseq=False)
    raw = f"{pfx}{operation}{sep}{qs}" if qs else f"{pfx}{operation}"

    try:
        max_len = int(get_settings().TG_CALLBACK_MAX_LEN)
    except Exception as e:
        biz.warn_once(_WARN_GENERIC, key="callback_codec:pack_failed", exc=e)
        max_len = 60

    if len(raw) <= max_len:
        return raw

    # Fallback: store payload and return tokenized form
    payload = {"prefix": pfx, "op": operation, "params": ps}
    try:
        tok = _put_payload(payload)
        tiny_qs = urlencode([("v", "2"), ("tok", tok)], doseq=False)
        return f"{pfx}{operation}{sep}{tiny_qs}"
    except Exception as e:
        # last resort: truncate (still better than crashing)
        biz.warn_once(_WARN_GENERIC, key="callback_codec:pack_tokenize_failed", exc=e)
        return raw[: max(1, max_len)]


def unpack(raw: str) -> Decoded:
    """Best-effort unpack for both legacy and new formats (incl. tokenized)."""
    s = str(raw or "")
    prefix = ""
    op = ""
    params: Dict[str, str] = {}

    if "?" in s:
        left, right = s.split("?", 1)
        if ":" in left:
            prefix, op = _split_prefix_op(left)
        else:
            prefix, op = "", left

        try:
            q = parse_qs(right, keep_blank_values=True)
            params = {k: (v[0] if isinstance(v, list) and v else "") for k, v in (q or {}).items()}
        except Exception as e:
            biz.warn_once(_WARN_GENERIC, key="callback_codec:unpack_failed", exc=e)
            params = {}

        tok = str(params.get("tok") or "").strip()
        if tok:
            try:
                payload = _get_payload(tok)
                if payload and isinstance(payload, dict):
                    prefix = str(payload.get("prefix") or prefix)
                    op = str(payload.get("op") or op)
                    p2 = payload.get("params") or {}
                    if isinstance(p2, dict):
                        params = {k: str(v) for k, v in p2.items()}
            except Exception as e:
                biz.warn_once(_WARN_GENERIC, key="callback_codec:unpack_inner_failed", exc=e)
                pass

        return Decoded(raw=s, prefix=prefix, op=op, params=params)

    # legacy: prefix is first token up to ':' (kept by most flows)
    if ":" in s:
        prefix, op = _split_prefix_op(s)
    else:
        prefix, op = "", s

    return Decoded(raw=s, prefix=prefix, op=op, params=params)


def _split_prefix_op(s: str) -> Tuple[str, str]:
    # prefix = first segment incl trailing ':' if present in known patterns
    parts = s.split(":", 1)
    if len(parts) == 1:
        return "", s
    # Keep the ':' in prefix if it already contains a trailing ':' in callers
    p0 = parts[0] + ":"
    rest = parts[1]
    # op is next segment (may still include ':'...)
    op = rest
    return p0, op
