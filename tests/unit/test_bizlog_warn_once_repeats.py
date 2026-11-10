from __future__ import annotations

import logging
import uuid

from core.logging.bizlog import get_biz_logger

biz = get_biz_logger("tests.bizlog.warn_once_repeats")
_MSG = "⚠️ 测试告警：仅用于验证去重计数。建议：无需处理。"


def _group_conclusions(caplog, title: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if title in r.getMessage() and "完成" in r.getMessage()]


def test_warn_once_repeat_counts_towards_group_by_default(caplog) -> None:
    # 防御性异常处理里被去重掉的重复告警，默认仍计入所在分组，汇总行能看出「又发生过」。
    key = f"default-{uuid.uuid4().hex}"
    biz.warn_once(_MSG, key=key)
    caplog.set_level(logging.INFO)

    with biz.group("重复告警默认计数"):
        biz.warn_once(_MSG, key=key)

    (record,) = _group_conclusions(caplog, "重复告警默认计数")
    assert record.levelno == logging.WARNING
    assert "含跳过" in record.getMessage()


def test_warn_once_repeat_not_counted_when_count_repeats_false(caplog) -> None:
    # 环境类提示（如开发机 /data 不可写的路径回退）每次请求都会走到；重复命中不能把每个分组都标成「含跳过」。
    key = f"static-{uuid.uuid4().hex}"
    biz.warn_once(_MSG, key=key, count_repeats=False)
    caplog.set_level(logging.INFO)

    with biz.group("重复告警不计数"):
        biz.warn_once(_MSG, key=key, count_repeats=False)

    (record,) = _group_conclusions(caplog, "重复告警不计数")
    assert record.levelno == logging.INFO
    assert "含跳过" not in record.getMessage()
    assert all("count_repeats" not in (getattr(r, "kv", None) or {}) for r in caplog.records)
