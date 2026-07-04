from __future__ import annotations

import asyncio
import importlib.util as _ilu
from pathlib import Path as _Path
from types import SimpleNamespace

_HELPER_PATH = _Path(__file__).with_name("test_type_hub_usecase_live_prefix_pr85.py")
_spec = _ilu.spec_from_file_location("_th_live_prefix_helper_m3", _HELPER_PATH)
_helper = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_helper)
_load_type_hub_usecase_with_fake_prefix_modules = _helper._load_type_hub_usecase_with_fake_prefix_modules


def _cb(tok: str, action: str = "offline") -> dict:
    return {
        "data": f"type_hub:{action}:{tok}",
        "id": "cbid-1",
        "from": {"id": 2},
        "message": {"chat": {"id": 1}, "message_id": 5},
    }


def test_expired_session_answers_expired_not_processing(monkeypatch) -> None:
    """M3: 会话过期时必须直接告知'已过期'，不得先弹'已收到，后台处理中…'造成反馈矛盾。"""
    usecase, _prefixes, answers, _sent, _cleared, edited, _popped, session_items = _load_type_hub_usecase_with_fake_prefix_modules(
        monkeypatch
    )
    # No session seeded for the token -> expired path.
    asyncio.run(usecase.process_type_hub_callback(_cb("MISSING")))

    joined = " | ".join(answers)
    assert "已收到，后台处理中" not in joined, f"expired path must not ACK '处理中': {answers}"
    assert any("过期" in a for a in answers), f"expired path must answer '会话已过期': {answers}"


def test_done_card_second_click_answers_used_not_processing(monkeypatch) -> None:
    """M3: 卡片已使用(done)后再点非 close 类型，必须明确提示'已使用过'，不得静默或弹'处理中'。"""
    usecase, _prefixes, answers, _sent, _cleared, _edited, _popped, session_items = _load_type_hub_usecase_with_fake_prefix_modules(
        monkeypatch
    )
    session_items["TOK1"] = SimpleNamespace(chat_id=1, user_id=2, message_id=5, data={"done": True})

    asyncio.run(usecase.process_type_hub_callback(_cb("TOK1", action="offline")))

    joined = " | ".join(answers)
    assert "已收到，后台处理中" not in joined, f"done card must not ACK '处理中': {answers}"
    assert any(("使用过" in a) or ("已处理" in a) for a in answers), f"done card must answer a clear used/processed hint: {answers}"
