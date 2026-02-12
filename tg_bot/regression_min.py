from __future__ import annotations

"""Minimal regression cases (no pytest).

Run:
    python -m tg_bot.regression_min

These cases are intentionally tiny and focus on fragile edges:
- Parser classification: Share / Offline / H
- H preview pagination checkmarks
- Expired token click (H)
- Photo caption: QR cancel / expire (clears keyboard first)
"""

import asyncio
import time
from typing import Any, Dict, List, Tuple


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _flatten_inline_keyboard(rm: Dict[str, Any]) -> List[Dict[str, str]]:
    rows = (rm or {}).get("inline_keyboard") or []
    out: List[Dict[str, str]] = []
    for row in rows:
        if isinstance(row, list):
            for b in row:
                if isinstance(b, dict):
                    out.append(b)
    return out


def test_parse_classification() -> None:
    from .common.parser import parse_incoming_text

    # Share
    s1 = "https://115.com/s/sw60op83nuc?password=y909"
    r = parse_incoming_text(s1)
    _assert(r.get("kind") == "url_sets", "share: kind should be url_sets")
    _assert(s1 in (r.get("share_urls") or []), "share: share_urls should include the url")
    _assert(not (r.get("offline_urls") or []), "share: offline_urls should be empty")
    _assert(not (r.get("http_other_urls") or []), "share: http_other_urls should be empty")

    # Offline
    m1 = "magnet:?xt=urn:btih:0123456789ABCDEF0123456789ABCDEF01234567&dn=test"
    r = parse_incoming_text(m1)
    _assert(r.get("kind") == "url_sets", "offline: kind should be url_sets")
    _assert(m1 in (r.get("offline_urls") or []), "offline: offline_urls should include magnet")
    _assert(not (r.get("share_urls") or []), "offline: share_urls should be empty")

    # H (other http)
    h1 = "https://example.com/path/file.torrent"
    r = parse_incoming_text(h1)
    _assert(r.get("kind") == "url_sets", "H: kind should be url_sets")
    _assert(h1 in (r.get("http_other_urls") or []), "H: http_other_urls should include the url")
    _assert(not (r.get("share_urls") or []), "H: share_urls should be empty")

    # Regression: URLs that only *contain* '115.com/s/' in their path must NOT be treated as share links.
    h2 = "https://example.com/115.com/s/abcd?password=1"
    r = parse_incoming_text(h2)
    _assert(r.get("kind") == "url_sets", "H2: kind should be url_sets")
    _assert(h2 in (r.get("http_other_urls") or []), "H2: http_other_urls should include the url")
    _assert(not (r.get("share_urls") or []), "H2: share_urls should be empty")


def test_h_preview_checkmarks() -> None:
    from tg_bot.features.http_other.service import _build_preview_keyboard

    tok = "t0"
    page_items = list(range(0, 8))
    sel = {0, 4, 7}
    kb = _build_preview_keyboard(tok, page=0, total_pages=3, items=page_items, sel=sel)
    btns = _flatten_inline_keyboard(kb)
    texts = {b.get("text") for b in btns}
    _assert("1✅" in texts, "H preview: selected item 1 should show ✅")
    _assert("5✅" in texts, "H preview: selected item 5 should show ✅")
    _assert("8✅" in texts, "H preview: selected item 8 should show ✅")
    _assert("2⬜️" in texts, "H preview: unselected item should show ⬜️")


async def test_h_toggle_persist_across_pages() -> None:
    from tg_bot.features.http_other import service as hof

    calls: List[Tuple[str, Any]] = []

    async def stub_answer(_id: str, text: str, show_alert: bool = False) -> None:
        calls.append(("answer", text))

    async def stub_clear(chat_id: int, message_id: int) -> None:
        calls.append(("clear", (chat_id, message_id)))

    async def stub_edit(chat_id: int, message_id: int, text: str, reply_markup: Any = None) -> None:
        calls.append(("edit", (chat_id, message_id, text, reply_markup)))

    async def stub_send(chat_id: int, text: str, reply_markup: Any = None) -> None:
        calls.append(("send", (chat_id, text, reply_markup)))

    # monkeypatch telegram I/O
    hof.tg_answer_callback = stub_answer
    hof.tg_clear_keyboard = stub_clear
    hof.tg_edit_message_kb = stub_edit
    hof.tg_send_message = stub_send

    tok = "tokp"
    hof.SESSION_MANAGER.create(
        hof._H_SCOPE,
        token=tok,
        chat_id=1,
        user_id=2,
        message_id=99,
        data={
            "share_urls": [],
            "urls": [f"https://example.com/u{i}" for i in range(20)],
            "ctx": {},
            "groups": ["rec"] * 20,
            "sel": set(),
            "page": 0,
        },
        ttl_sec=int(hof._H_SESSION_TTL_SEC),
        sliding=True,
    )

    # Toggle an item on page 2 (idx=10)
    cb_toggle = {
        "id": "1",
        "from": {"id": 2},
        "data": f"{hof.HTTP_OTHER_CB_PREFIX}toggle:{tok}:10",
        "message": {"message_id": 99, "chat": {"id": 1}},
    }
    await hof.process_http_other_callback(cb_toggle)
    it = hof.SESSION_MANAGER.get_item(hof._H_SCOPE, tok)
    _assert(it and (10 in (it.data.get("sel") or set())), "toggle: selection should include idx=10")

    # Turn page to 1 and ensure selection still kept
    cb_page = {
        "id": "2",
        "from": {"id": 2},
        "data": f"{hof.HTTP_OTHER_CB_PREFIX}page:{tok}:1",
        "message": {"message_id": 99, "chat": {"id": 1}},
    }
    await hof.process_http_other_callback(cb_page)
    it = hof.SESSION_MANAGER.get_item(hof._H_SCOPE, tok)
    _assert(it and (10 in (it.data.get("sel") or set())), "page: selection should persist across pages")


async def test_h_expired_token_click() -> None:
    from tg_bot.features.http_other import service as hof

    calls: List[Tuple[str, Any]] = []

    async def stub_answer(_id: str, text: str, show_alert: bool = False) -> None:
        calls.append(("answer", text))

    async def stub_clear(chat_id: int, message_id: int) -> None:
        calls.append(("clear", (chat_id, message_id)))

    # monkeypatch telegram I/O
    hof.tg_answer_callback = stub_answer
    hof.tg_clear_keyboard = stub_clear

    dead = "deadbeef"
    hof.SESSION_MANAGER.pop(hof._H_SCOPE, dead)

    cb = {
        "id": "9",
        "from": {"id": 2},
        "data": f"{hof.HTTP_OTHER_CB_PREFIX}close:{dead}",
        "message": {"message_id": 88, "chat": {"id": 1}},
    }
    await hof.process_http_other_callback(cb)
    _assert(any(x[0] == "clear" for x in calls), "expired token: should clear keyboard")


async def test_photo_caption_cancel_and_expire() -> None:
    import tg_bot.features.cloud115.qr_login as qr
    from tg_bot.features.cloud115 import service as c115

    calls: List[Tuple[str, Any]] = []

    async def stub_answer(_id: str, text: str, show_alert: bool = False) -> None:
        calls.append(("answer", text))

    async def stub_clear(chat_id: int, message_id: int) -> None:
        calls.append(("clear", (chat_id, message_id)))

    async def stub_edit_kb(chat_id: int, message_id: int, text: str, reply_markup: Any = None) -> None:
        calls.append(("edit_kb", (chat_id, message_id, text, reply_markup)))

    async def stub_edit_clear(chat_id: int, message_id: int, text: Any) -> None:
        # Simulate the new default behavior: clear keyboard first.
        await stub_clear(chat_id, message_id)
        calls.append(("edit_clear", (chat_id, message_id, str(text))))

    async def stub_delete(chat_id: int, message_id: int) -> None:
        calls.append(("delete", (chat_id, message_id)))

    async def stub_send(chat_id: int, text: str, reply_markup: Any = None) -> None:
        calls.append(("send", (chat_id, text, reply_markup)))


    async def stub_poll(_uid: str) -> Dict[str, Any]:
        # Legacy/normalized shape is accepted by qr_login. Keep as string here.
        return {"status": "expired"}

    async def stub_poll_numeric(_uid: str) -> Dict[str, Any]:
        # Regression: 115 may return numeric status>=3 (e.g. 3/4/5) without a
        # helpful string; this must be treated as expired.
        return {"ok": True, "status": 3}

    # monkeypatch telegram I/O
    c115.tg_answer_callback = stub_answer
    c115.tg_clear_keyboard = stub_clear
    c115.tg_edit_message_kb = stub_edit_kb
    c115.tg_edit_message_clear_kb = stub_edit_clear
    qr.tg_delete_message = stub_delete
    c115.tg_send_message = stub_send
    c115.poll_qrcode_status = stub_poll

    uid = "u1"
    c115.QR_SESSIONS[uid] = {"ts": time.time()}
    qr.SESSION_MANAGER.create(
        c115._QR_META_SCOPE,
        token=uid,
        chat_id=1,
        user_id=2,
        message_id=777,
        data={"chat_id": 1, "message_id": 777, "user_id": 2},
        ttl_sec=int(c115._QR_META_TTL_SEC),
        sliding=True,
    )

    # cancel
    cb_cancel = {
        "id": "c1",
        "from": {"id": 2},
        "data": f"{c115.QR_CB_PREFIX}cancel:{uid}",
        "message": {"message_id": 777, "chat": {"id": 1}},
    }
    calls.clear()
    await qr._process_115qr_callback(cb_cancel)
    _assert(calls and calls[0][0] == "answer", "cancel: should answer callback")
    names = [x[0] for x in calls]
    if "delete" in names:
        # New UX: delete QR message, then send a short confirmation
        _assert(names.index("delete") > 0, "cancel: should delete message")
    else:
        # Fallback UX: clear keyboard must happen before edit
        _assert("clear" in names, "cancel: should clear keyboard")
        _assert("edit_kb" in names, "cancel: should edit message")
        _assert(names.index("clear") < names.index("edit_kb"), "cancel: clear should happen before edit")

    # expired via poll (string)
    uid2 = "u2"
    c115.QR_SESSIONS[uid2] = {"ts": time.time()}
    qr.SESSION_MANAGER.create(
        c115._QR_META_SCOPE,
        token=uid2,
        chat_id=1,
        user_id=2,
        message_id=778,
        data={"chat_id": 1, "message_id": 778, "user_id": 2},
        ttl_sec=int(c115._QR_META_TTL_SEC),
        sliding=True,
    )

    cb_poll = {
        "id": "c2",
        "from": {"id": 2},
        "data": f"{c115.QR_CB_PREFIX}poll:{uid2}",
        "message": {"message_id": 778, "chat": {"id": 1}},
    }
    calls.clear()
    await qr._process_115qr_callback(cb_poll)
    _assert(any(x[0] == "clear" for x in calls), "expire: should clear keyboard")

    # expired via poll (numeric status>=3)
    c115.poll_qrcode_status = stub_poll_numeric
    uid2b = "u2b"
    c115.QR_SESSIONS[uid2b] = {"ts": time.time()}
    qr.SESSION_MANAGER.create(
        c115._QR_META_SCOPE,
        token=uid2b,
        chat_id=1,
        user_id=2,
        message_id=780,
        data={"chat_id": 1, "message_id": 780, "user_id": 2},
        ttl_sec=int(c115._QR_META_TTL_SEC),
        sliding=True,
    )
    cb_poll2 = {
        "id": "c2b",
        "from": {"id": 2},
        "data": f"{c115.QR_CB_PREFIX}poll:{uid2b}",
        "message": {"message_id": 780, "chat": {"id": 1}},
    }
    calls.clear()
    await qr._process_115qr_callback(cb_poll2)
    _assert(any(x[0] == "clear" for x in calls), "expire numeric: should clear keyboard")

    # expire: meta missing -> should attempt clear+edit_clear
    uid3 = "u3"
    qr.SESSION_MANAGER.pop(c115._QR_META_SCOPE, uid3)
    calls.clear()
    cb_missing = {
        "id": "c3",
        "from": {"id": 2},
        "data": f"{c115.QR_CB_PREFIX}cancel:{uid3}",
        "message": {"message_id": 779, "chat": {"id": 1}},
    }
    await qr._process_115qr_callback(cb_missing)
    _assert(any(x[0] == "edit_clear" for x in calls), "meta missing: should edit_clear (and clear keyboard)")


async def main() -> None:
    test_parse_classification()
    test_h_preview_checkmarks()
    await test_h_toggle_persist_across_pages()
    await test_h_expired_token_click()
    await test_photo_caption_cancel_and_expire()
    print("OK: minimal regression cases passed")


if __name__ == "__main__":
    asyncio.run(main())
