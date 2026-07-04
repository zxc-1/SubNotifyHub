from __future__ import annotations

import importlib


def _qr_login():
    return importlib.import_module("tg_bot.features.cloud115.qr_login")


def test_cookie_fingerprint_never_reveals_prefix() -> None:
    mod = _qr_login()
    cookie = "UID=1234567890_A1_1700000000;CID=abcdef0123456789;SEID=deadbeefcafebabe0123456789"
    fp = mod._cookie_fingerprint(cookie)
    # 指纹不得包含 cookie 原文的任何前缀（尤其 UID=... 账号标识）
    assert "UID=" not in fp
    assert cookie[:20] not in fp
    # 应包含长度与短 hash，便于对比
    assert "len=" in fp and "h=" in fp


def test_cookie_fingerprint_empty() -> None:
    mod = _qr_login()
    assert mod._cookie_fingerprint("") == "(空)"


def test_cookie_mismatch_message_is_redacted() -> None:
    mod = _qr_login()
    normalized = "UID=1111111111_A1_1700000000;CID=cccccccccccccccc;SEID=ssssssssssssssss"
    effective = "UID=2222222222_B2_1700000001;CID=dddddddddddddddd;SEID=tttttttttttttttt"
    msg = mod._build_cookie_mismatch_message(normalized, effective)
    # 不得回显任一 cookie 的明文片段
    assert normalized[:60] not in msg
    assert effective[:60] not in msg
    assert "UID=1111111111" not in msg
    assert "UID=2222222222" not in msg
    # 仍需给出可诊断信息
    assert "指纹" in msg
    assert "docker-compose" in msg
