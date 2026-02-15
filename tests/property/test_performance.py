# -*- coding: utf-8 -*-
"""性能优化属性测试 - Property 56, 57, 58
Validates: Requirements 27.1, 27.2, 27.5
"""

from __future__ import annotations

import asyncio

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from services.dedup.integrations.cloud115_ops import BatchConfig, Cloud115FileOps
from services.dedup.utils.rate_limiter import ConcurrencyLimiter, RateLimiter, RateLimiterConfig
from services.dedup.utils.retry import RetryConfig, RetryHelper


def run_async(coro):
    """运行异步协程"""
    return asyncio.run(coro)


@st.composite
def rate_limiter_config_strategy(draw):
    """生成速率限制器配置"""
    return RateLimiterConfig(
        max_concurrent=draw(st.integers(min_value=1, max_value=10)),
        rate_limit_per_second=draw(st.floats(min_value=1.0, max_value=100.0)),
        burst_size=draw(st.integers(min_value=1, max_value=20)),
    )


@st.composite
def retry_config_strategy(draw):
    """生成重试配置"""
    base = draw(st.floats(min_value=0.001, max_value=0.01))
    return RetryConfig(
        max_retries=draw(st.integers(min_value=1, max_value=5)),
        base_delay=base,
        max_delay=draw(st.floats(min_value=0.1, max_value=1.0)),
        exponential_base=draw(st.floats(min_value=1.5, max_value=3.0)),
        jitter=False,  # 禁用抖动以便精确测试
    )


class MockCloud115Client:
    """模拟 115 客户端"""

    def __init__(self, files_per_dir: int = 50):
        self.files_per_dir = files_per_dir
        self.list_calls: list = []

    async def list_files(self, cid: int = 0, offset: int = 0, limit: int = 1000):
        self.list_calls.append({"cid": cid, "offset": offset, "limit": limit})
        start = offset
        end = min(offset + limit, self.files_per_dir)
        if start >= self.files_per_dir:
            return {"data": []}
        files = []
        for i in range(start, end):
            files.append(
                {
                    "fid": f"{cid}_{i}",
                    "n": f"video_{i}.mp4",
                    "s": 1024 * (i + 1),
                    "sha": f"sha_{i}",
                    "pc": f"pc_{i}",
                }
            )
        return {"data": files}


class TestBatchProcessing:
    """Property 56: 分批处理完整性测试"""

    @given(
        total_files=st.integers(min_value=0, max_value=5000),
        batch_size=st.integers(min_value=100, max_value=2000),
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_batch_size_respected(self, total_files: int, batch_size: int):
        """**Validates: Requirements 27.1** - 每批不超过指定大小"""
        client = MockCloud115Client(files_per_dir=total_files)
        config = BatchConfig(batch_size=batch_size, delay_between_batches=0)
        ops = Cloud115FileOps(client, config)

        async def run():
            return await ops.list_all_files(cid=0, recursive=False, video_only=False)

        run_async(run())

        # 验证每次调用的 limit 不超过 batch_size
        for call in client.list_calls:
            assert call["limit"] <= batch_size

    @given(total_files=st.integers(min_value=0, max_value=3000))
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_all_files_processed(self, total_files: int):
        """**Validates: Requirements 27.1** - 所有文件都被处理"""
        client = MockCloud115Client(files_per_dir=total_files)
        config = BatchConfig(batch_size=1000, delay_between_batches=0)
        ops = Cloud115FileOps(client, config)

        async def run():
            return await ops.list_all_files(cid=0, recursive=False, video_only=False)

        files = run_async(run())
        assert len(files) == total_files

    @given(
        total_files=st.integers(min_value=1, max_value=5000),
        batch_size=st.integers(min_value=100, max_value=1000),
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_batch_operations_complete(self, total_files: int, batch_size: int):
        """**Validates: Requirements 27.1** - 分批操作完整性"""
        client = MockCloud115Client(files_per_dir=total_files)
        config = BatchConfig(batch_size=batch_size, delay_between_batches=0)
        ops = Cloud115FileOps(client, config)

        async def run():
            return await ops.list_all_files(cid=0, recursive=False, video_only=False)

        files = run_async(run())
        # 核心验证：所有文件都被获取
        assert len(files) == total_files
        # 验证至少有一次调用
        assert len(client.list_calls) >= 1


class TestConcurrencyControl:
    """Property 57: 并发限制有效性测试"""

    @given(config=rate_limiter_config_strategy())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_max_concurrent_respected(self, config: RateLimiterConfig):
        """**Validates: Requirements 27.2** - 并发数不超过限制"""
        limiter = ConcurrencyLimiter(max_concurrent=config.max_concurrent)
        assert limiter.max_concurrent == config.max_concurrent
        assert limiter.available_slots == config.max_concurrent

    @given(config=rate_limiter_config_strategy())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_rate_limiter_stats(self, config: RateLimiterConfig):
        """**Validates: Requirements 27.2** - 速率限制器统计正确"""
        limiter = RateLimiter(config)
        stats = limiter.get_stats()
        assert stats["max_concurrent"] == config.max_concurrent
        assert stats["rate_limit_per_second"] == config.rate_limit_per_second
        assert stats["available_tokens"] >= 0
        assert stats["available_tokens"] <= config.burst_size

    @given(max_concurrent=st.integers(min_value=1, max_value=20))
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_concurrency_limiter_context(self, max_concurrent: int):
        """**Validates: Requirements 27.2** - 并发限制器上下文管理"""
        limiter = ConcurrencyLimiter(max_concurrent=max_concurrent)
        assert limiter.available_slots == max_concurrent
        assert limiter.active_count == 0


class TestRetryMechanism:
    """Property 58: 重试机制正确性测试"""

    @given(
        attempt=st.integers(min_value=1, max_value=10),
        base_delay=st.floats(min_value=0.01, max_value=0.1),
        max_delay=st.floats(min_value=0.5, max_value=2.0),
        exp_base=st.floats(min_value=1.5, max_value=3.0),
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_delay_calculation(self, attempt: int, base_delay: float, max_delay: float, exp_base: float):
        """**Validates: Requirements 27.5** - 延迟计算正确（指数退避）"""
        config = RetryConfig(
            base_delay=base_delay,
            max_delay=max_delay,
            exponential_base=exp_base,
            jitter=False,
        )
        helper = RetryHelper(config)
        delay = helper.calculate_delay(attempt)

        expected = base_delay * (exp_base ** (attempt - 1))
        expected = min(expected, max_delay)
        assert abs(delay - expected) < 0.001

    @given(max_retries=st.integers(min_value=1, max_value=5))
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_retry_count(self, max_retries: int):
        """**Validates: Requirements 27.5** - 重试次数不超过配置"""
        config = RetryConfig(max_retries=max_retries, base_delay=0.001, jitter=False)
        helper = RetryHelper(config)
        fail_count = 0

        async def always_fail():
            nonlocal fail_count
            fail_count += 1
            raise ValueError("Always fails")

        async def run():
            return await helper.execute(always_fail)

        result = run_async(run())
        assert not result.success
        # 总尝试次数 = 1 (初始) + max_retries (重试)
        assert fail_count == max_retries + 1

    @given(max_retries=st.integers(min_value=1, max_value=5))
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_success_no_retry(self, max_retries: int):
        """**Validates: Requirements 27.5** - 成功时不重试"""
        config = RetryConfig(max_retries=max_retries, base_delay=0.001, jitter=False)
        helper = RetryHelper(config)
        call_count = 0

        async def always_succeed():
            nonlocal call_count
            call_count += 1
            return "success"

        async def run():
            return await helper.execute(always_succeed)

        result = run_async(run())
        assert result.success
        assert result.result == "success"
        assert call_count == 1

    @given(
        max_retries=st.integers(min_value=2, max_value=5),
        fail_times=st.integers(min_value=0, max_value=3),
    )
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_error_recording(self, max_retries: int, fail_times: int):
        """**Validates: Requirements 27.5** - 错误记录正确"""
        config = RetryConfig(max_retries=max_retries, base_delay=0.001, jitter=False)
        helper = RetryHelper(config)
        call_count = 0

        async def fail_then_succeed():
            nonlocal call_count
            call_count += 1
            if call_count <= fail_times:
                raise ValueError(f"Fail {call_count}")
            return "success"

        async def run():
            return await helper.execute(fail_then_succeed)

        result = run_async(run())

        if fail_times <= max_retries:
            assert result.success
            assert len(result.errors) == fail_times
        else:
            assert not result.success
            assert len(result.errors) == max_retries + 1
