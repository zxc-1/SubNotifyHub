from __future__ import annotations

import os
import threading

import pytest

from settings.runtime import reload_settings, set_settings


@pytest.fixture(autouse=True)
def _reset_settings(tmp_path):
    set_settings(None)
    os.environ["TG_BOT_DB_PATH"] = str(tmp_path / "tg_bot_test.db")
    reload_settings()
    yield
    set_settings(None)
    os.environ.pop("TG_BOT_DB_PATH", None)


def test_mem_tokens_guarded_by_lock() -> None:
    """M5: 内存 token fallback 的复合读写必须由一把可重入锁保护，消除并发竞态。"""
    from tg_bot.common import callback_codec

    assert hasattr(callback_codec, "_MEM_LOCK"), "expected _MEM_LOCK guarding _MEM_TOKENS"
    # RLock 允许 _put/_get 内部再调 _mem_cleanup 而不自锁死。
    assert isinstance(callback_codec._MEM_LOCK, type(threading.RLock()))


def test_concurrent_mem_put_get_no_race(monkeypatch) -> None:
    """M5: 强制走内存 fallback 时，多线程并发 put/get 不得抛异常且不丢 token。"""
    from tg_bot.common import callback_codec
    from tg_bot.storage.tables import callback_tokens

    # Force the sqlite path to fail so _put_payload/_get_payload use _MEM_TOKENS.
    def _boom_put(*_a, **_k):
        raise RuntimeError("sqlite unavailable (forced)")

    def _boom_get(*_a, **_k):
        raise RuntimeError("sqlite unavailable (forced)")

    monkeypatch.setattr(callback_tokens, "put_payload", _boom_put)
    monkeypatch.setattr(callback_tokens, "get_payload", _boom_get)
    monkeypatch.setattr(callback_codec, "_mem_cleanup", lambda now: None, raising=True)

    with callback_codec._MEM_LOCK:
        callback_codec._MEM_TOKENS.clear()

    errors: list[BaseException] = []
    tokens: list[str] = []
    lock = threading.Lock()

    def _worker(idx: int) -> None:
        try:
            for i in range(50):
                tok = callback_codec._put_payload({"i": idx, "j": i})
                got = callback_codec._get_payload(tok)
                assert got == {"i": idx, "j": i}
                with lock:
                    tokens.append(tok)
        except BaseException as exc:  # noqa: BLE001 - surface any race error
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"concurrent mem token access raised: {errors[:3]}"
    assert len(tokens) == 8 * 50
