from __future__ import annotations

import asyncio
import contextlib
import importlib.util as _ilu
import logging
import os
from pathlib import Path

import pytest

from core.suppress import safe_hash8
from settings.runtime import reload_settings, set_settings
from tg_bot.storage import db as storage_db
from tg_bot.storage import schema
from tg_bot.storage.tables import callback_tokens, sessions

# 回调令牌 / 会话令牌是按钮回调的查表键：日志里只留 token_hash 方便关联，原值不落日志。


@pytest.fixture
def isolated_tg_db(tmp_path: Path):
    os.environ["TG_BOT_DB_PATH"] = str(tmp_path / "tg_bot_redaction.db")
    set_settings(None)
    reload_settings()
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""
    schema.init_db()
    yield
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""
    os.environ.pop("TG_BOT_DB_PATH", None)
    set_settings(None)
    reload_settings()


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    handler = _Capture()
    base = logging.getLogger(name)
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield handler.records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


def _sql(statement: str, params: tuple) -> None:
    def _w(c):
        c.execute(statement, params)
        c.commit()

    storage_db._with_retry(_w, retries=2)


def _assert_redacted(fields: dict, raw: str) -> None:
    assert "token" not in fields
    assert fields["token_hash"] == safe_hash8(raw)
    assert all(raw not in str(value) for value in fields.values())


def _only_record(records: list[logging.LogRecord]) -> dict:
    (record,) = records
    return dict(record.kv)


def test_callback_token_bad_expiry_logs_hash_only(isolated_tg_db, monkeypatch) -> None:
    monkeypatch.setenv("BIZ_DETAIL", "1")
    token = callback_tokens.put_payload({"a": 1})
    _sql("UPDATE tg_callback_token SET exp_ts=? WHERE token=?", ("not-a-number", token))
    with _capture(callback_tokens.__name__) as records:
        assert callback_tokens.get_payload(token) == {"a": 1}
    _assert_redacted(_only_record(records), token)


def test_callback_token_delete_failure_logs_hash_only(isolated_tg_db, monkeypatch) -> None:
    monkeypatch.setenv("BIZ_DETAIL", "1")
    token = callback_tokens.put_payload({"a": 1})
    _sql("UPDATE tg_callback_token SET exp_ts=? WHERE token=?", (1.0, token))

    def _broken_delete(_token: str) -> None:
        raise RuntimeError("db locked")

    monkeypatch.setattr(callback_tokens, "delete_token", _broken_delete)
    with _capture(callback_tokens.__name__) as records:
        assert callback_tokens.get_payload(token) is None
    _assert_redacted(_only_record(records), token)


def test_callback_token_bad_payload_logs_hash_only(isolated_tg_db, monkeypatch) -> None:
    monkeypatch.setenv("BIZ_DETAIL", "1")
    token = callback_tokens.put_payload({"a": 1})
    _sql("UPDATE tg_callback_token SET payload_json=? WHERE token=?", ("{broken", token))
    with _capture(callback_tokens.__name__) as records:
        assert callback_tokens.get_payload(token) is None
    _assert_redacted(_only_record(records), token)


def test_session_bad_data_logs_hash_only(isolated_tg_db, monkeypatch) -> None:
    monkeypatch.setenv("BIZ_DETAIL", "1")
    token = "sessiontok42"
    sessions.upsert_session(
        scope="type_hub",
        token=token,
        chat_id=1,
        user_id=2,
        message_id=3,
        data={"k": "v"},
        ttl_sec=600,
        sliding=False,
        created_ts=1.0,
        touched_ts=1.0,
        exp_ts=4102444800.0,
    )
    _sql("UPDATE tg_session SET data_json=? WHERE token=?", ("{broken", token))
    with _capture(sessions.__name__) as records:
        row = sessions.get_session("type_hub", token)
    assert row is not None and row["data"] == {}
    _assert_redacted(_only_record(records), token)


_HELPER_PATH = Path(__file__).with_name("test_type_hub_usecase_live_prefix_pr85.py")
_spec = _ilu.spec_from_file_location("_th_redaction_helper", _HELPER_PATH)
_helper = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_helper)


class _FakePm:
    def __init__(self) -> None:
        self.message_id = 5
        self.done_fail_texts: list[str] = []

    async def step(self, *args, **kwargs) -> None:
        return None

    async def info(self, *args, **kwargs) -> None:
        return None

    async def done_ok(self, text: str) -> None:
        return None

    async def done_fail(self, text: str) -> None:
        self.done_fail_texts.append(text)

    def start_heartbeat(self, *, hint: str = "", interval_s: float = 3.0):
        stop = asyncio.Event()

        async def _beat() -> None:
            await stop.wait()

        return asyncio.create_task(_beat()), stop


class _RecordingBiz:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __getattr__(self, level: str):
        return lambda *args, **kwargs: self.calls.append((level, kwargs))


def _run_type_hub_job(monkeypatch, *, action: str) -> _RecordingBiz:
    usecase, *_ = _helper._load_type_hub_usecase_with_fake_prefix_modules(monkeypatch)
    recorder = _RecordingBiz()
    usecase.biz = recorder

    async def _exploding_share_flow(**kwargs) -> None:
        raise RuntimeError("share flow exploded")

    usecase._run_share_flow = _exploding_share_flow
    asyncio.run(
        usecase._run_action_job(
            action=action,
            pm=_FakePm(),
            chat_id=1,
            user_id=2,
            chat_type="private",
            share_urls=["https://example.invalid/s/abc"],
            offline_urls=[],
            hdhive_urls=[],
            wp_path_id=None,
            tmdb_id=None,
            season=None,
            hint_text=None,
            hint_text_raw=None,
            job_id="job1",
            tok="cbtok777",
        )
    )
    return recorder


@pytest.mark.parametrize(("action", "level"), [("bogus-action", "warn"), ("share", "fail")])
def test_type_hub_job_logs_hash_only(monkeypatch, action: str, level: str) -> None:
    recorder = _run_type_hub_job(monkeypatch, action=action)
    logged = [kwargs for name, kwargs in recorder.calls if name == level and kwargs.get("stage") == "type_hub"]
    assert logged, recorder.calls
    _assert_redacted(logged[0], "cbtok777")
