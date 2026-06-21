import sys
from types import ModuleType, SimpleNamespace

from crawler.delivery_notify import _cfg_deliver_notify_enabled, _task_notify_allowed

fake_notify = ModuleType("crawler.notify")


async def _fake_send_tg(message: str) -> None:  # pragma: no cover
    return None


fake_notify.send_tg = _fake_send_tg
sys.modules.setdefault("crawler.notify", fake_notify)


def test_task_notify_allowed_falls_back_to_cfg_for_success() -> None:
    cfg = SimpleNamespace(deliver_notify_success=True, deliver_notify_failed=False)
    task = {"id": "t1", "notify_success": None, "notify_failed": None}

    assert _task_notify_allowed(task, "success", cfg=cfg) is True


def test_task_notify_allowed_falls_back_to_cfg_for_failed() -> None:
    cfg = SimpleNamespace(deliver_notify_success=False, deliver_notify_failed=True)
    task = {"id": "t2", "notify_success": None, "notify_failed": None}

    assert _task_notify_allowed(task, "failed", cfg=cfg) is True


def test_task_notify_allowed_ignores_legacy_cd2_terminal_flags() -> None:
    cfg = SimpleNamespace(deliver_cd2_notify_success=False, deliver_cd2_notify_failed=False)
    task = {"id": "t3", "notify_success": None, "notify_failed": None}

    assert _task_notify_allowed(task, "success", cfg=cfg) is True
    assert _task_notify_allowed(task, "failed", cfg=cfg) is True


def test_global_notify_switch_prefers_new_field_over_legacy_alias() -> None:
    cfg = SimpleNamespace(
        deliver_notify_enabled=False,
    )

    assert _cfg_deliver_notify_enabled(cfg) is False


def test_global_notify_switch_ignores_legacy_alias_when_new_field_missing() -> None:
    cfg = SimpleNamespace(deliver_cd2_notify_enabled=False)

    assert _cfg_deliver_notify_enabled(cfg) is True


def test_global_notify_switch_parses_false_string() -> None:
    cfg = SimpleNamespace(deliver_notify_enabled="false")

    assert _cfg_deliver_notify_enabled(cfg) is False


def test_task_notify_allowed_parses_false_string_flags() -> None:
    cfg = SimpleNamespace(deliver_notify_success=True, deliver_notify_failed=True)

    assert _task_notify_allowed({"notify_success": "false"}, "success", cfg=cfg) is False
    assert _task_notify_allowed({"notify_failed": "false"}, "failed", cfg=cfg) is False
