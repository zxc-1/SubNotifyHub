from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
JOB_CALLBACKS_PATH = ROOT / "tg_bot/common/job_callbacks.py"


def _load(monkeypatch, *, job, answer_raises=False, edit_raises=False):
    """Load job_callbacks with a recording logger + controllable tg api failures.

    Returns (module, warn_calls) where warn_calls is list of (msg, key).
    """
    warn_calls: list[tuple[str, object]] = []

    def _warn_once(msg, *args, key=None, **kwargs):
        del args, kwargs
        warn_calls.append((str(msg), key))

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(warn_once=_warn_once)

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(_cbid, _text, *a, **k):
        del a, k
        if answer_raises:
            raise RuntimeError("boom-answer")

    async def _edit_message_kb(_chat_id, _message_id, _text, reply_markup=None, *a, **k):
        del reply_markup, a, k
        if edit_raises:
            raise RuntimeError("boom-edit")

    async def _clear_keyboard(_chat_id, _message_id, *a, **k):
        del a, k
        if edit_raises:
            raise RuntimeError("boom-clear-keyboard")

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_edit_message_kb = _edit_message_kb
    tg_bot_api_module.tg_clear_keyboard = _clear_keyboard

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(JOB="job:")

    jobs_module = ModuleType("tg_bot.storage.tables.jobs")
    jobs_module.get_job = lambda _job_id: job
    jobs_module.request_cancel = lambda _job_id: None

    def _pkg(name):
        m = ModuleType(name)
        m.__path__ = []  # type: ignore[attr-defined]
        return m

    module = ModuleType("tg_bot.common.job_callbacks")
    module.__file__ = str(JOB_CALLBACKS_PATH)
    module.__package__ = "tg_bot.common"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": _pkg("tg_bot"),
        "tg_bot.common": _pkg("tg_bot.common"),
        "tg_bot.callbacks": _pkg("tg_bot.callbacks"),
        "tg_bot.storage": _pkg("tg_bot.storage"),
        "tg_bot.storage.tables": _pkg("tg_bot.storage.tables"),
        "core": _pkg("core"),
        "ports": _pkg("ports"),
        "core.logging": logging_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.storage.tables.jobs": jobs_module,
        "tg_bot.common.job_callbacks": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(JOB_CALLBACKS_PATH.read_text(encoding="utf-8"), str(JOB_CALLBACKS_PATH), "exec"), module.__dict__)
    return module, warn_calls


def _cb(data="job:cancel:j-1"):
    return {"data": data, "id": "cb-1", "from": {"id": 7}, "message": {"chat": {"id": 1}, "message_id": 2, "text": "t"}}


def test_all_warn_once_calls_carry_explicit_key(monkeypatch) -> None:
    """M10: 每个 warn_once 都必须带 key，否则同一模块内同文案会被折叠。"""
    # owner mismatch (chat 1 vs job chat 999) + answer raises -> hits the no-auth answer failure site
    module, warn_calls = _load(monkeypatch, job={"chat_id": 999, "user_id": 7}, answer_raises=True)
    asyncio.run(module.on_job_callback(_cb()))
    assert warn_calls, "expected at least one warn_once"
    for msg, key in warn_calls:
        assert key, f"warn_once missing explicit key for message: {msg!r}"


def test_distinct_failure_sites_use_distinct_keys(monkeypatch) -> None:
    """M10: 两个不同故障点即便复用相同文案，也必须用不同 key 才不会互相折叠。"""
    # Site A: owner mismatch + answer raises
    _mod_a, warn_a = _load(monkeypatch, job={"chat_id": 999, "user_id": 7}, answer_raises=True)
    asyncio.run(_mod_a.on_job_callback(_cb()))

    # Site B: owner match, answer ok, edit(clear keyboard) raises
    _mod_b, warn_b = _load(monkeypatch, job={"chat_id": 1, "user_id": 7}, edit_raises=True)
    asyncio.run(_mod_b.on_job_callback(_cb()))

    keys_a = {k for _m, k in warn_a}
    keys_b = {k for _m, k in warn_b}
    assert keys_a, "site A produced no warn_once"
    assert keys_b, "site B produced no warn_once"
    assert keys_a.isdisjoint(keys_b), f"distinct failure sites share a warn_once key: {keys_a & keys_b}"
