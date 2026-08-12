from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tg_bot.features.hdhive import callbacks


class _UnlockSession:
    def get_item(self, scope: str, token: str, *, touch: bool = True):  # type: ignore[no-untyped-def]
        assert scope == "hdhive"
        return SimpleNamespace(
            chat_id=100,
            user_id=200,
            data={
                "group_data": {"pan115": [{"slug": "s1", "unlock_points": 5, "is_unlocked": False}]},
                "media_info": {},
            },
        )


def _install_common_stubs(monkeypatch, spawn_calls: list[str]) -> None:
    async def _answer(cbid: str, text: str, *args):  # type: ignore[no-untyped-def]
        return None

    async def _edit(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    async def _spawn(coro, *args, **kwargs):  # type: ignore[no-untyped-def]
        # Keep the guarded body alive long enough for a concurrent click to overlap.
        spawn_calls.append(str(kwargs.get("name") or ""))
        await asyncio.sleep(0.05)
        # Avoid "coroutine was never awaited" warnings for the real job coro.
        if asyncio.iscoroutine(coro):
            coro.close()
        return None

    async def _ensure(**kwargs):  # type: ignore[no-untyped-def]
        return SimpleNamespace(message_id=kwargs.get("message_id", 0))

    monkeypatch.setattr(callbacks, "SESSION_MANAGER", _UnlockSession())
    monkeypatch.setattr(callbacks, "tg_answer_callback", _answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _edit)
    monkeypatch.setattr(callbacks, "spawn_bg_task", _spawn)
    monkeypatch.setattr(callbacks.TgProgressMessage, "ensure", staticmethod(_ensure))


def test_hdhive_unlock_double_click_spawns_only_once(monkeypatch) -> None:
    spawn_calls: list[str] = []
    _install_common_stubs(monkeypatch, spawn_calls)

    cb = {
        "data": "hdhive:unlock:tok-1:pan115:s1",
        "id": "cb-unlock",
        "message": {"chat": {"id": 100}, "message_id": 300},
        "from": {"id": 200},
    }

    async def _run() -> None:
        await asyncio.gather(
            callbacks.process_hdhive_callback(dict(cb)),
            callbacks.process_hdhive_callback(dict(cb)),
        )

    asyncio.run(_run())

    # Idempotency guard must prevent a second unlock job (double point-charge).
    assert len(spawn_calls) == 1


def test_hdhive_forbidden_user_gets_single_forbidden_answer(monkeypatch) -> None:
    answers: list[str] = []

    async def _answer(cbid: str, text: str, *args):  # type: ignore[no-untyped-def]
        answers.append(text)

    async def _edit(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    class _Session:
        def get_item(self, scope, token, *, touch=True):  # type: ignore[no-untyped-def]
            return SimpleNamespace(chat_id=100, user_id=200, data={})

    monkeypatch.setattr(callbacks, "SESSION_MANAGER", _Session())
    monkeypatch.setattr(callbacks, "tg_answer_callback", _answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _edit)

    asyncio.run(
        callbacks.process_hdhive_callback(
            {
                "data": "hdhive:back:tok-1",
                "id": "cb-1",
                "message": {"chat": {"id": 100}, "message_id": 300},
                "from": {"id": 999},
            }
        )
    )

    # Owner check must run before ACK: forbidden user must NOT first see "已收到".
    assert answers == ["无权限：该按钮只允许原发送者操作"]


@pytest.mark.parametrize(
    ("unlock_points", "is_unlocked", "existing_url", "expected_do_unlock"),
    [
        (0, False, None, True),
        ("0", "false", None, True),
        (0, False, "https://115cdn.com/s/already-unlocked", False),
        (None, False, None, False),
        (5, True, None, False),
    ],
)
def test_hdhive_free_resource_only_auto_unlocks_known_zero_point_items(
    monkeypatch,
    unlock_points: object,
    is_unlocked: object,
    existing_url: str | None,
    expected_do_unlock: bool,
) -> None:
    captured: list[bool] = []
    spawn_calls: list[str] = []
    _install_common_stubs(monkeypatch, spawn_calls)

    class _FreeLockedSession:
        def get_item(self, _scope: str, _token: str, *, touch: bool = True):  # type: ignore[no-untyped-def]
            return SimpleNamespace(
                chat_id=100,
                user_id=200,
                data={
                    "group_data": {
                        "115": [
                            {
                                "slug": "free-locked",
                                "unlock_points": unlock_points,
                                "is_unlocked": is_unlocked,
                                "full_url": existing_url,
                            }
                        ]
                    },
                    "media_info": {},
                },
            )

    async def _noop_job() -> None:
        return None

    def _capture_job(**kwargs):  # type: ignore[no-untyped-def]
        captured.append(bool(kwargs["do_unlock"]))
        return _noop_job()

    monkeypatch.setattr(callbacks, "SESSION_MANAGER", _FreeLockedSession())
    monkeypatch.setattr(callbacks, "_hdhive_fetch_job", _capture_job)

    asyncio.run(
        callbacks.process_hdhive_callback(
            {
                "data": "hdhive:res:tok-1:115:0",
                "id": "cb-free",
                "message": {"chat": {"id": 100}, "message_id": 300},
                "from": {"id": 200},
            }
        )
    )

    assert captured == [expected_do_unlock]
