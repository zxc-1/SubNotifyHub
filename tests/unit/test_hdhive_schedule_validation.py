"""HDHive 自动签到排期：保存时就拦下无效的调度方式、时间窗口和 Cron。

以前这三项只在前端标红，照样能保存；保存后 planner 才发现无效，随机窗口每 10 分钟报错，
Cron 无效则整个签到服务停到下次重启。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import build_env_key_mapping
from services.admin_config.usecases import AdminConfigUsecase


def _invalid(field_name: str, value: object) -> str | None:
    return AdminConfigEnvCodec().validate_field_value(section="hdhive", field_name=field_name, value=value)


@pytest.mark.parametrize("value", ["random", "cron", "Cron", " random ", "", None])
def test_schedule_mode_accepts_known_modes(value):
    assert _invalid("checkin_schedule_mode", value) is None


@pytest.mark.parametrize("value", ["crontab", "daily", "1", True])
def test_schedule_mode_rejects_unknown_modes(value):
    assert _invalid("checkin_schedule_mode", value) == "hdhive.checkin_schedule_mode"


@pytest.mark.parametrize("field_name", ["checkin_random_window_start", "checkin_random_window_end"])
@pytest.mark.parametrize("value", ["08:00", "8:30", "23:59", "00:00", None])
def test_window_accepts_hhmm(field_name, value):
    assert _invalid(field_name, value) is None


@pytest.mark.parametrize("field_name", ["checkin_random_window_start", "checkin_random_window_end"])
@pytest.mark.parametrize("value", ["", "  ", "24:00", "08:60", "8:5", "0800", "08:00:00", "早上八点", 8])
def test_window_rejects_non_hhmm(field_name, value):
    assert _invalid(field_name, value) == f"hdhive.{field_name}"


@pytest.mark.parametrize("value", ["5 9 * * *", "*/15 8-20 * * 1-5", "0 9 * * MON", "", None])
def test_cron_accepts_five_field_expressions(value):
    assert _invalid("checkin_cron", value) is None


@pytest.mark.parametrize("value", ["5 9 * *", "60 9 * * *", "5 24 * * *", "every day", "0 5 9 * * *"])
def test_cron_rejects_invalid_expressions(value):
    assert _invalid("checkin_cron", value) == "hdhive.checkin_cron"


def _usecase(settings: SimpleNamespace) -> tuple[AdminConfigUsecase, list[dict[str, str | None]]]:
    writes: list[dict[str, str | None]] = []

    async def _apply_runtime(_app, _changed_keys=None):
        return None

    usecase = AdminConfigUsecase(
        settings_provider=lambda: settings,
        env_loader=lambda: {},
        env_updater=lambda changes, verify: writes.append(dict(changes)) or True,
        reload_settings_fn=lambda: None,
        strict_reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime,
        config_key_mapping=build_env_key_mapping(),
    )
    return usecase, writes


def _window_settings(start: str = "08:00", end: str = "22:00") -> SimpleNamespace:
    return SimpleNamespace(HDHIVE_CHECKIN_RANDOM_WINDOW_START=start, HDHIVE_CHECKIN_RANDOM_WINDOW_END=end)


@pytest.mark.asyncio
@pytest.mark.parametrize(("start", "end"), [("22:00", "08:00"), ("09:00", "09:00")])
async def test_save_rejects_window_whose_start_is_not_before_end(start, end):
    usecase, writes = _usecase(_window_settings())

    result = await usecase.save_unified_config(
        {"hdhive": {"checkin_random_window_start": start, "checkin_random_window_end": end}},
        app=None,
        user="admin",
    )

    assert result["ok"] is False
    assert "hdhive.checkin_random_window_start" in result["detail"]
    assert writes == []


@pytest.mark.asyncio
async def test_save_checks_one_sided_window_change_against_current_value():
    # 只改开始时间：要和当前生效的结束时间比，而不是只看自己格式对不对。
    usecase, writes = _usecase(_window_settings(start="08:00", end="10:00"))

    result = await usecase.save_unified_config({"hdhive": {"checkin_random_window_start": "11:00"}}, app=None, user="admin")

    assert result["ok"] is False
    assert "hdhive.checkin_random_window_start" in result["detail"]
    assert writes == []


@pytest.mark.asyncio
async def test_save_accepts_valid_window_change():
    usecase, writes = _usecase(_window_settings(start="08:00", end="10:00"))

    result = await usecase.save_unified_config({"hdhive": {"checkin_random_window_end": "21:30"}}, app=None, user="admin")

    assert result["ok"] is True
    assert writes == [{"HDHIVE_CHECKIN_RANDOM_WINDOW_END": "21:30"}]


@pytest.mark.asyncio
async def test_untouched_window_does_not_block_other_hdhive_changes():
    # 窗口是旧数据里就存在的问题，这次没改它，就不拦这次保存。
    usecase, writes = _usecase(_window_settings(start="22:00", end="08:00"))

    result = await usecase.save_unified_config({"hdhive": {"checkin_cron": "0 8 * * *"}}, app=None, user="admin")

    assert result["ok"] is True
    assert writes == [{"HDHIVE_CHECKIN_CRON": "0 8 * * *"}]


@pytest.mark.asyncio
async def test_save_rejects_invalid_cron_without_writing():
    usecase, writes = _usecase(_window_settings())

    result = await usecase.save_unified_config({"hdhive": {"checkin_cron": "60 9 * * *"}}, app=None, user="admin")

    assert result["ok"] is False
    assert "hdhive.checkin_cron" in result["detail"]
    assert writes == []


@pytest.mark.asyncio
async def test_import_applies_same_schedule_validation():
    usecase, writes = _usecase(_window_settings())

    result = await usecase.import_config(
        {
            "meta": {"kind": "config-export", "schema_version": 2},
            "config": {"hdhive": {"checkin_schedule_mode": "weekly", "checkin_cron": "5 9 * * *"}},
        },
        app=None,
        user="admin",
    )

    assert result["ok"] is False
    assert "hdhive.checkin_schedule_mode" in result["detail"]
    assert writes == []
