"""定时任务属性测试

Property 39: 定时任务配置有效性
Property 40: 定时任务执行正确性

Validates: Requirements 17.1, 17.4, 17.5, 17.6
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from core.time_utils import parse_iso_datetime_utc
from services.dedup.services.scheduler import (
    CronParser,
    DedupScheduler,
    ScheduleConfig,
    ScheduleStatus,
)


def run_async(coro):
    """运行异步协程的辅助函数"""
    loop = asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(coro)
        pending_tasks = [task for task in asyncio.all_tasks(loop) if not task.done()]
        if pending_tasks:
            task_names = ", ".join(task.get_name() for task in pending_tasks)
            for task in pending_tasks:
                task.cancel()
            loop.run_until_complete(asyncio.gather(*pending_tasks, return_exceptions=True))
            raise AssertionError(f"run_async closed with pending tasks: {task_names}")
        return result
    finally:
        loop.close()


# ============================================================================
# 策略定义
# ============================================================================


@st.composite
def valid_cron_field_strategy(draw, min_val: int, max_val: int):
    """生成有效的 cron 字段"""
    field_type = draw(st.sampled_from(["star", "number", "range", "list", "step"]))

    if field_type == "star":
        return "*"
    elif field_type == "number":
        return str(draw(st.integers(min_value=min_val, max_value=max_val)))
    elif field_type == "range":
        start = draw(st.integers(min_value=min_val, max_value=max_val - 1))
        end = draw(st.integers(min_value=start + 1, max_value=max_val))
        return f"{start}-{end}"
    elif field_type == "list":
        values = draw(
            st.lists(
                st.integers(min_value=min_val, max_value=max_val),
                min_size=1,
                max_size=3,
                unique=True,
            )
        )
        return ",".join(str(v) for v in sorted(values))
    else:  # step
        step = draw(st.integers(min_value=1, max_value=max(1, (max_val - min_val) // 2)))
        return f"*/{step}"


@st.composite
def valid_cron_expression_strategy(draw):
    """生成有效的 cron 表达式"""
    minute = draw(valid_cron_field_strategy(0, 59))
    hour = draw(valid_cron_field_strategy(0, 23))
    day = draw(valid_cron_field_strategy(1, 31))
    month = draw(valid_cron_field_strategy(1, 12))
    weekday = draw(valid_cron_field_strategy(0, 6))
    return f"{minute} {hour} {day} {month} {weekday}"


@st.composite
def invalid_cron_expression_strategy(draw):
    """生成无效的 cron 表达式"""
    invalid_type = draw(
        st.sampled_from(
            [
                "too_few_fields",
                "too_many_fields",
                "invalid_minute",
                "invalid_hour",
                "invalid_day",
                "invalid_month",
                "invalid_weekday",
                "invalid_char",
            ]
        )
    )

    if invalid_type == "too_few_fields":
        return "* * * *"
    elif invalid_type == "too_many_fields":
        return "* * * * * *"
    elif invalid_type == "invalid_minute":
        return "60 * * * *"
    elif invalid_type == "invalid_hour":
        return "* 24 * * *"
    elif invalid_type == "invalid_day":
        return "* * 32 * *"
    elif invalid_type == "invalid_month":
        return "* * * 13 *"
    elif invalid_type == "invalid_weekday":
        return "* * * * 7"
    else:
        return "* * * * abc"


@st.composite
def schedule_config_strategy(draw):
    """生成 ScheduleConfig"""
    schedule_type = draw(st.sampled_from(["cron", "interval"]))

    if schedule_type == "cron":
        cron_expression = draw(valid_cron_expression_strategy())
    else:
        cron_expression = None

    return ScheduleConfig(
        enabled=draw(st.booleans()),
        schedule_type=schedule_type,
        cron_expression=cron_expression,
        interval_hours=draw(st.integers(min_value=1, max_value=168)),
        scan_target=draw(st.sampled_from(["115", "emby", "all"])),
        use_incremental=draw(st.booleans()),
        auto_clean=draw(st.booleans()),
        clean_mode=draw(st.sampled_from(["move", "trash", "delete"])),
        notify_on_complete=draw(st.booleans()),
    )


# ============================================================================
# Property 39: 定时任务配置有效性
# ============================================================================


class TestScheduleConfigValidity:
    """Property 39: 定时任务配置有效性

    Validates: Requirements 17.1
    """

    @given(cron_expr=valid_cron_expression_strategy())
    @settings(max_examples=100)
    def test_valid_cron_expression_accepted(self, cron_expr: str):
        """有效的 cron 表达式应被接受

        **Validates: Requirements 17.1**
        """
        assert CronParser.is_valid(cron_expr)

    @given(cron_expr=invalid_cron_expression_strategy())
    @settings(max_examples=50)
    def test_invalid_cron_expression_rejected(self, cron_expr: str):
        """无效的 cron 表达式应被拒绝

        **Validates: Requirements 17.1**
        """
        assert not CronParser.is_valid(cron_expr)

    @given(config=schedule_config_strategy())
    @settings(max_examples=100, deadline=None)
    def test_valid_config_accepted(self, config: ScheduleConfig):
        """有效的配置应被接受

        **Validates: Requirements 17.1**
        """

        async def run_test():
            scheduler = DedupScheduler()
            try:
                result = await scheduler.update_config(config)
                current = await scheduler.get_config()
                return result, current
            finally:
                await scheduler.stop()

        result, current = run_async(run_test())
        assert result is True

        # 验证配置已更新
        assert current.enabled == config.enabled
        assert current.schedule_type == config.schedule_type
        assert current.scan_target == config.scan_target

    @given(interval_hours=st.integers(min_value=-100, max_value=0))
    @settings(max_examples=50)
    def test_invalid_interval_rejected(self, interval_hours: int):
        """无效的间隔时间应被拒绝

        **Validates: Requirements 17.1**
        """
        config = ScheduleConfig(
            enabled=True,
            schedule_type="interval",
            interval_hours=interval_hours,
        )
        scheduler = DedupScheduler()
        result = run_async(scheduler.update_config(config))
        assert result is False

    @given(cron_expr=invalid_cron_expression_strategy())
    @settings(max_examples=50)
    def test_invalid_cron_config_rejected(self, cron_expr: str):
        """无效的 cron 配置应被拒绝

        **Validates: Requirements 17.1**
        """
        config = ScheduleConfig(
            enabled=True,
            schedule_type="cron",
            cron_expression=cron_expr,
        )
        scheduler = DedupScheduler()
        result = run_async(scheduler.update_config(config))
        assert result is False

    def test_enabled_cron_config_without_expression_rejected(self):
        """启用 cron 模式时缺少 cron_expression 应被拒绝"""
        config = ScheduleConfig(
            enabled=True,
            schedule_type="cron",
            cron_expression=None,
        )

        async def run_test():
            scheduler = DedupScheduler()
            try:
                return await scheduler.update_config(config)
            finally:
                await scheduler.stop()

        result = run_async(run_test())
        assert result is False


# ============================================================================
# Property 40: 定时任务执行正确性
# ============================================================================


class TestScheduleExecution:
    """Property 40: 定时任务执行正确性

    Validates: Requirements 17.4, 17.5, 17.6
    """

    @given(config=schedule_config_strategy())
    @settings(max_examples=100, deadline=None)
    def test_status_reflects_config(self, config: ScheduleConfig):
        """状态应反映配置

        **Validates: Requirements 17.6**
        """

        async def run_test():
            scheduler = DedupScheduler()
            try:
                await scheduler.update_config(config)
                return await scheduler.get_status()
            finally:
                await scheduler.stop()

        status = run_async(run_test())
        assert status.enabled == config.enabled

    @given(
        interval_hours=st.integers(min_value=1, max_value=168),
    )
    @settings(max_examples=50)
    def test_next_run_time_calculated_for_interval(self, interval_hours: int):
        """间隔模式应计算下次执行时间

        **Validates: Requirements 17.6**
        """
        config = ScheduleConfig(
            enabled=True,
            schedule_type="interval",
            interval_hours=interval_hours,
        )

        async def run_test():
            scheduler = DedupScheduler()
            try:
                await scheduler.update_config(config)
                return await scheduler.get_status()
            finally:
                await scheduler.stop()

        status = run_async(run_test())

        # 启用时应有下次执行时间
        assert status.next_run_time is not None

        # 下次执行时间应在未来
        next_run = parse_iso_datetime_utc(status.next_run_time)
        assert next_run > datetime.now() - timedelta(minutes=1)

    @given(cron_expr=valid_cron_expression_strategy())
    @settings(max_examples=50, deadline=None)
    def test_next_run_time_calculated_for_cron(self, cron_expr: str):
        """cron 模式应计算下次执行时间

        **Validates: Requirements 17.6**
        """
        config = ScheduleConfig(
            enabled=True,
            schedule_type="cron",
            cron_expression=cron_expr,
        )

        async def run_test():
            scheduler = DedupScheduler()
            try:
                await scheduler.update_config(config)
                return await scheduler.get_status()
            finally:
                await scheduler.stop()

        status = run_async(run_test())

        # 启用时应有下次执行时间（除非 cron 表达式永远不匹配）
        if status.next_run_time:
            next_run = parse_iso_datetime_utc(status.next_run_time)
            assert next_run > datetime.now() - timedelta(minutes=1)

    @given(config=schedule_config_strategy())
    @settings(max_examples=50)
    def test_disabled_schedule_no_next_run(self, config: ScheduleConfig):
        """禁用的任务不应有下次执行时间

        **Validates: Requirements 17.3**
        """
        config.enabled = False

        async def run_test():
            scheduler = DedupScheduler()
            try:
                await scheduler.update_config(config)
                return await scheduler.get_status()
            finally:
                await scheduler.stop()

        status = run_async(run_test())
        assert status.next_run_time is None

    def test_manual_trigger_returns_task_id(self):
        """手动触发应返回任务 ID

        **Validates: Requirements 17.7**
        """

        async def run_test():
            scheduler = DedupScheduler()
            try:
                task_id = await scheduler.trigger_now()

                # 应返回任务 ID
                assert task_id is not None
                assert task_id.startswith("manual-")
            finally:
                await scheduler.stop()

        run_async(run_test())

    def test_cannot_trigger_while_running(self):
        """运行中不能再次触发

        **Validates: Requirements 17.7**
        """

        async def run_test():
            # 创建一个会阻塞的回调
            async def slow_scan(**kwargs):
                await asyncio.sleep(10)
                return "test-task-id"

            scheduler = DedupScheduler(scan_callback=slow_scan)

            # 第一次触发
            task_id1 = await scheduler.trigger_now()
            assert task_id1 is not None

            # 等待任务开始
            await asyncio.sleep(0.1)

            # 第二次触发应失败（因为正在运行）
            task_id2 = await scheduler.trigger_now()
            assert task_id2 is None

            # 停止调度器
            await scheduler.stop()

        run_async(run_test())


# ============================================================================
# Cron 解析器测试
# ============================================================================


class TestCronParser:
    """Cron 解析器测试"""

    @given(
        minute=st.integers(min_value=0, max_value=59),
        hour=st.integers(min_value=0, max_value=23),
        day=st.integers(min_value=1, max_value=28),
        month=st.integers(min_value=1, max_value=12),
        weekday=st.integers(min_value=0, max_value=6),
    )
    @settings(max_examples=100)
    def test_specific_time_matches(
        self,
        minute: int,
        hour: int,
        day: int,
        month: int,
        weekday: int,
    ):
        """特定时间应匹配对应的 cron 表达式"""
        # 创建匹配特定时间的 cron 表达式
        cron_expr = f"{minute} {hour} {day} {month} {weekday}"

        # 创建对应的时间（注意：Python weekday 0=周一，cron weekday 0=周日）
        # 我们需要找到一个匹配的年份
        for year in range(2020, 2030):
            try:
                dt = datetime(year, month, day, hour, minute)
                python_weekday = dt.weekday()
                cron_weekday = (python_weekday + 1) % 7

                if cron_weekday == weekday:
                    assert CronParser.matches(cron_expr, dt)
                    break
            except ValueError:
                continue

    @given(cron_expr=valid_cron_expression_strategy())
    @settings(max_examples=100, deadline=None)
    def test_next_run_time_in_future(self, cron_expr: str):
        """下次执行时间应在未来"""
        now = datetime.now()
        next_run = CronParser.get_next_run_time(cron_expr, now)

        if next_run is not None:
            assert next_run > now

    @given(cron_expr=valid_cron_expression_strategy())
    @settings(max_examples=100, deadline=None)
    def test_next_run_time_matches_expression(self, cron_expr: str):
        """下次执行时间应匹配 cron 表达式"""
        now = datetime.now()
        next_run = CronParser.get_next_run_time(cron_expr, now)

        if next_run is not None:
            assert CronParser.matches(cron_expr, next_run)

    def test_star_matches_all(self):
        """星号应匹配所有值"""
        cron_expr = "* * * * *"

        # 任意时间都应匹配
        now = datetime.now()
        assert CronParser.matches(cron_expr, now)

    def test_step_expression(self):
        """步进表达式应正确解析"""
        # 每 5 分钟
        cron_expr = "*/5 * * * *"

        dt_0 = datetime(2024, 1, 1, 12, 0)
        dt_5 = datetime(2024, 1, 1, 12, 5)
        dt_3 = datetime(2024, 1, 1, 12, 3)

        assert CronParser.matches(cron_expr, dt_0)
        assert CronParser.matches(cron_expr, dt_5)
        assert not CronParser.matches(cron_expr, dt_3)

    def test_range_expression(self):
        """范围表达式应正确解析"""
        # 工作日 9-17 点
        cron_expr = "0 9-17 * * 1-5"

        # 周一 10:00 应匹配
        dt_match = datetime(2024, 1, 1, 10, 0)  # 2024-01-01 是周一

        # 周日 10:00 不应匹配
        dt_no_match = datetime(2024, 1, 7, 10, 0)  # 2024-01-07 是周日

        assert CronParser.matches(cron_expr, dt_match)
        assert not CronParser.matches(cron_expr, dt_no_match)


# ============================================================================
# 数据模型序列化测试
# ============================================================================


class TestSchedulerModels:
    """调度器数据模型测试"""

    @given(config=schedule_config_strategy())
    @settings(max_examples=100)
    def test_config_round_trip(self, config: ScheduleConfig):
        """ScheduleConfig 序列化 Round-Trip"""
        data = config.to_dict()
        restored = ScheduleConfig.from_dict(data)

        assert restored.enabled == config.enabled
        assert restored.schedule_type == config.schedule_type
        assert restored.cron_expression == config.cron_expression
        assert restored.interval_hours == config.interval_hours
        assert restored.scan_target == config.scan_target
        assert restored.use_incremental == config.use_incremental
        assert restored.auto_clean == config.auto_clean
        assert restored.clean_mode == config.clean_mode
        assert restored.notify_on_complete == config.notify_on_complete

    @given(
        enabled=st.booleans(),
        running=st.booleans(),
        total_runs=st.integers(min_value=0, max_value=1000),
        successful_runs=st.integers(min_value=0, max_value=1000),
        failed_runs=st.integers(min_value=0, max_value=1000),
    )
    @settings(max_examples=100)
    def test_status_round_trip(
        self,
        enabled: bool,
        running: bool,
        total_runs: int,
        successful_runs: int,
        failed_runs: int,
    ):
        """ScheduleStatus 序列化 Round-Trip"""
        status = ScheduleStatus(
            enabled=enabled,
            running=running,
            total_runs=total_runs,
            successful_runs=successful_runs,
            failed_runs=failed_runs,
        )

        data = status.to_dict()
        restored = ScheduleStatus.from_dict(data)

        assert restored.enabled == status.enabled
        assert restored.running == status.running
        assert restored.total_runs == status.total_runs
        assert restored.successful_runs == status.successful_runs
        assert restored.failed_runs == status.failed_runs
