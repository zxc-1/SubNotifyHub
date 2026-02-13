from types import ModuleType, SimpleNamespace
import sys


fake_notify = ModuleType("crawler.notify")


async def _fake_send_tg(message: str) -> None:  # pragma: no cover
    return None


fake_notify.send_tg = _fake_send_tg
sys.modules.setdefault("crawler.notify", fake_notify)

from crawler.delivery_notify import _task_notify_allowed


def test_task_notify_allowed_falls_back_to_cfg_for_success() -> None:
    cfg = SimpleNamespace(deliver_cd2_notify_success=True, deliver_cd2_notify_failed=False)
    task = {"id": "t1", "notify_success": None, "notify_failed": None}

    assert _task_notify_allowed(task, "success", cfg=cfg) is True


def test_task_notify_allowed_falls_back_to_cfg_for_failed() -> None:
    cfg = SimpleNamespace(deliver_cd2_notify_success=False, deliver_cd2_notify_failed=True)
    task = {"id": "t2", "notify_success": None, "notify_failed": None}

    assert _task_notify_allowed(task, "failed", cfg=cfg) is True
