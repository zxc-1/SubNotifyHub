"""速率限制器

实现 115 API 并发限制和请求速率控制。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional, TypeVar

T = TypeVar("T")


@dataclass
class RateLimiterConfig:
    """速率限制配置"""
    max_concurrent: int = 5  # 最大并发请求数
    rate_limit_per_second: float = 10.0  # 每秒请求限制
    burst_size: int = 10  # 突发请求数


class RateLimiter:
    """速率限制器
    
    使用信号量控制并发数，使用令牌桶算法控制请求速率。
    """
    
    def __init__(self, config: Optional[RateLimiterConfig] = None):
        """初始化
        
        Args:
            config: 速率限制配置
        """
        self._config = config or RateLimiterConfig()
        self._semaphore = asyncio.Semaphore(self._config.max_concurrent)
        self._tokens = float(self._config.burst_size)
        self._last_update = time.monotonic()
        self._lock = asyncio.Lock()
        
        # 统计信息
        self._total_requests = 0
        self._waiting_requests = 0
        self._rejected_requests = 0
    
    @property
    def max_concurrent(self) -> int:
        """获取最大并发数"""
        return self._config.max_concurrent
    
    @property
    def rate_limit(self) -> float:
        """获取每秒请求限制"""
        return self._config.rate_limit_per_second
    
    @property
    def current_waiting(self) -> int:
        """当前等待的请求数"""
        return self._waiting_requests
    
    @property
    def total_requests(self) -> int:
        """总请求数"""
        return self._total_requests
    
    async def acquire(self, timeout: Optional[float] = None) -> bool:
        """获取执行许可
        
        Args:
            timeout: 超时时间（秒），None 表示无限等待
        
        Returns:
            是否成功获取许可
        """
        self._waiting_requests += 1
        try:
            # 等待并发许可
            if timeout is not None:
                try:
                    await asyncio.wait_for(
                        self._semaphore.acquire(),
                        timeout=timeout,
                    )
                except asyncio.TimeoutError:
                    self._rejected_requests += 1
                    return False
            else:
                await self._semaphore.acquire()
            
            # 等待速率限制
            await self._wait_for_token()
            
            self._total_requests += 1
            return True
        finally:
            self._waiting_requests -= 1
    
    def release(self) -> None:
        """释放执行许可"""
        self._semaphore.release()
    
    async def _wait_for_token(self) -> None:
        """等待令牌（速率限制）"""
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_update
            
            # 补充令牌
            self._tokens = min(
                self._config.burst_size,
                self._tokens + elapsed * self._config.rate_limit_per_second,
            )
            self._last_update = now
            
            # 如果没有令牌，等待
            if self._tokens < 1:
                wait_time = (1 - self._tokens) / self._config.rate_limit_per_second
                await asyncio.sleep(wait_time)
                self._tokens = 0
            else:
                self._tokens -= 1
    
    async def execute(
        self,
        func: Callable[..., Any],
        *args: Any,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> T:
        """在速率限制下执行函数
        
        Args:
            func: 要执行的异步函数
            *args: 位置参数
            timeout: 获取许可的超时时间
            **kwargs: 关键字参数
        
        Returns:
            函数返回值
        
        Raises:
            TimeoutError: 获取许可超时
        """
        if not await self.acquire(timeout):
            raise TimeoutError("Failed to acquire rate limiter permit")
        
        try:
            return await func(*args, **kwargs)
        finally:
            self.release()
    
    def get_stats(self) -> dict:
        """获取统计信息"""
        return {
            "max_concurrent": self._config.max_concurrent,
            "rate_limit_per_second": self._config.rate_limit_per_second,
            "total_requests": self._total_requests,
            "waiting_requests": self._waiting_requests,
            "rejected_requests": self._rejected_requests,
            "available_tokens": self._tokens,
        }


class ConcurrencyLimiter:
    """简单并发限制器
    
    仅控制并发数，不控制速率。
    """
    
    def __init__(self, max_concurrent: int = 5):
        """初始化
        
        Args:
            max_concurrent: 最大并发数
        """
        self._max_concurrent = max_concurrent
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._active_count = 0
        self._lock = asyncio.Lock()
    
    @property
    def max_concurrent(self) -> int:
        """获取最大并发数"""
        return self._max_concurrent
    
    @property
    def active_count(self) -> int:
        """当前活跃的请求数"""
        return self._active_count
    
    @property
    def available_slots(self) -> int:
        """可用槽位数"""
        return self._max_concurrent - self._active_count
    
    async def __aenter__(self) -> "ConcurrencyLimiter":
        """进入上下文"""
        await self._semaphore.acquire()
        async with self._lock:
            self._active_count += 1
        return self
    
    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """退出上下文"""
        async with self._lock:
            self._active_count -= 1
        self._semaphore.release()
    
    async def execute(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> T:
        """在并发限制下执行函数
        
        Args:
            func: 要执行的异步函数
            *args: 位置参数
            **kwargs: 关键字参数
        
        Returns:
            函数返回值
        """
        async with self:
            return await func(*args, **kwargs)


# 默认实例
_default_rate_limiter: Optional[RateLimiter] = None
_default_concurrency_limiter: Optional[ConcurrencyLimiter] = None


def get_rate_limiter(config: Optional[RateLimiterConfig] = None) -> RateLimiter:
    """获取默认速率限制器
    
    Args:
        config: 配置（首次调用时设置）
    
    Returns:
        RateLimiter 实例
    """
    global _default_rate_limiter
    if _default_rate_limiter is None or config is not None:
        _default_rate_limiter = RateLimiter(config)
    return _default_rate_limiter


def get_concurrency_limiter(max_concurrent: int = 5) -> ConcurrencyLimiter:
    """获取默认并发限制器
    
    Args:
        max_concurrent: 最大并发数
    
    Returns:
        ConcurrencyLimiter 实例
    """
    global _default_concurrency_limiter
    if _default_concurrency_limiter is None:
        _default_concurrency_limiter = ConcurrencyLimiter(max_concurrent)
    return _default_concurrency_limiter
