"""重试机制

实现指数退避重试策略，最多重试 3 次。
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional, Set, Type, TypeVar

T = TypeVar("T")


@dataclass
class RetryConfig:
    """重试配置"""
    max_retries: int = 3  # 最大重试次数
    base_delay: float = 1.0  # 基础延迟（秒）
    max_delay: float = 30.0  # 最大延迟（秒）
    exponential_base: float = 2.0  # 指数退避基数
    jitter: bool = True  # 是否添加随机抖动
    jitter_factor: float = 0.1  # 抖动因子 (0-1)
    retryable_exceptions: Set[Type[Exception]] = field(
        default_factory=lambda: {Exception}
    )


@dataclass
class RetryResult:
    """重试结果"""
    success: bool = False
    result: Any = None
    attempts: int = 0
    total_delay: float = 0.0
    last_error: Optional[Exception] = None
    errors: List[str] = field(default_factory=list)


class RetryHelper:
    """重试助手
    
    支持指数退避策略和可配置的重试条件。
    """
    
    def __init__(self, config: Optional[RetryConfig] = None):
        """初始化
        
        Args:
            config: 重试配置
        """
        self._config = config or RetryConfig()
    
    @property
    def max_retries(self) -> int:
        """获取最大重试次数"""
        return self._config.max_retries
    
    @property
    def base_delay(self) -> float:
        """获取基础延迟"""
        return self._config.base_delay
    
    def calculate_delay(self, attempt: int) -> float:
        """计算第 N 次重试的延迟时间
        
        Args:
            attempt: 重试次数（从 1 开始）
        
        Returns:
            延迟时间（秒）
        """
        # 指数退避
        delay = self._config.base_delay * (
            self._config.exponential_base ** (attempt - 1)
        )
        
        # 限制最大延迟
        delay = min(delay, self._config.max_delay)
        
        # 添加随机抖动
        if self._config.jitter:
            jitter_range = delay * self._config.jitter_factor
            delay += random.uniform(-jitter_range, jitter_range)
            delay = max(0, delay)  # 确保非负
        
        return delay
    
    def should_retry(self, exception: Exception) -> bool:
        """判断是否应该重试
        
        Args:
            exception: 捕获的异常
        
        Returns:
            是否应该重试
        """
        return any(
            isinstance(exception, exc_type)
            for exc_type in self._config.retryable_exceptions
        )
    
    async def execute(
        self,
        func: Callable[..., Any],
        *args: Any,
        on_retry: Optional[Callable[[int, Exception, float], None]] = None,
        **kwargs: Any,
    ) -> RetryResult:
        """执行带重试的函数
        
        Args:
            func: 要执行的异步函数
            *args: 位置参数
            on_retry: 重试回调 (attempt, exception, delay)
            **kwargs: 关键字参数
        
        Returns:
            重试结果
        """
        result = RetryResult()
        last_exception: Optional[Exception] = None
        
        for attempt in range(1, self._config.max_retries + 2):  # +1 for initial, +1 for range
            result.attempts = attempt
            
            try:
                result.result = await func(*args, **kwargs)
                result.success = True
                return result
            except Exception as e:
                last_exception = e
                result.errors.append(f"Attempt {attempt}: {type(e).__name__}: {str(e)}")
                result.last_error = e
                
                # 检查是否应该重试
                if attempt > self._config.max_retries:
                    break
                
                if not self.should_retry(e):
                    break
                
                # 计算延迟
                delay = self.calculate_delay(attempt)
                result.total_delay += delay
                
                # 回调
                if on_retry:
                    on_retry(attempt, e, delay)
                
                # 等待
                await asyncio.sleep(delay)
        
        result.success = False
        return result
    
    async def execute_with_fallback(
        self,
        func: Callable[..., Any],
        fallback: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """执行带重试和回退的函数
        
        Args:
            func: 主函数
            fallback: 回退函数
            *args: 位置参数
            **kwargs: 关键字参数
        
        Returns:
            函数返回值
        """
        result = await self.execute(func, *args, **kwargs)
        
        if result.success:
            return result.result
        
        # 执行回退
        return await fallback(*args, **kwargs)


def retry(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    exponential_base: float = 2.0,
    retryable_exceptions: Optional[Set[Type[Exception]]] = None,
) -> Callable:
    """重试装饰器
    
    Args:
        max_retries: 最大重试次数
        base_delay: 基础延迟
        max_delay: 最大延迟
        exponential_base: 指数退避基数
        retryable_exceptions: 可重试的异常类型
    
    Returns:
        装饰器函数
    """
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        config = RetryConfig(
            max_retries=max_retries,
            base_delay=base_delay,
            max_delay=max_delay,
            exponential_base=exponential_base,
            retryable_exceptions=retryable_exceptions or {Exception},
        )
        helper = RetryHelper(config)
        
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = await helper.execute(func, *args, **kwargs)
            if result.success:
                return result.result
            if result.last_error:
                raise result.last_error
            raise RuntimeError("Retry failed without exception")
        
        return wrapper
    
    return decorator


# 默认实例
_default_retry_helper: Optional[RetryHelper] = None


def get_retry_helper(config: Optional[RetryConfig] = None) -> RetryHelper:
    """获取默认重试助手
    
    Args:
        config: 配置（首次调用时设置）
    
    Returns:
        RetryHelper 实例
    """
    global _default_retry_helper
    if _default_retry_helper is None or config is not None:
        _default_retry_helper = RetryHelper(config)
    return _default_retry_helper
