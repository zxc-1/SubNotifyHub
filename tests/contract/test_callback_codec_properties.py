from __future__ import annotations

import random
import string

from tg_bot.common.callback_codec import pack, unpack


def _rand_ascii(n: int) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choice(alphabet) for _ in range(n))


def test_callback_codec_roundtrip_small_params():
    random.seed(1337)
    for _ in range(200):
        params = {
            "a": _rand_ascii(6),
            "b": _rand_ascii(8),
        }
        raw = pack("t:", "op", params)
        dec = unpack(raw)
        assert dec.prefix == "t:"
        assert dec.op == "op"
        # v=1 is auto-added
        assert dec.params.get("v") == "1"
        assert dec.params.get("a") == params["a"]
        assert dec.params.get("b") == params["b"]


def test_callback_codec_token_fallback_roundtrip():
    random.seed(2025)
    # Create a payload that surely exceeds default max_len (60)
    big = _rand_ascii(200)
    params = {"x": big, "y": "1"}
    raw = pack("t:", "op", params)
    # token form should contain v=2 (unless storage fails, then it truncates)
    if "tok=" in raw:
        dec = unpack(raw)
        assert dec.prefix == "t:"
        assert dec.op == "op"
        assert dec.params.get("v") == "1"
        assert dec.params.get("x") == big
        assert dec.params.get("y") == "1"
    else:
        # last resort: truncation - still must not crash unpack
        dec = unpack(raw)
        assert dec.prefix == "t:"
        assert dec.op == "op"
