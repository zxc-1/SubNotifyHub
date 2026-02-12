"""ExceptionMetrics 单元测试和属性测试。

测试异常指标收集器的基本功能。

**Feature: exception-handling-improvement**
**Property 7: 异常指标计数准确性**

**Validates: Requirements 6.1**
"""

from __future__ import annotations

import pytest

try:
    from hypothesis import given, strategies as st, settings, assume
    HAS_HYPOTHESIS = True
except ImportError:
    HAS_HYPOTHESIS = False
    def given(*args, **kwargs):
        def decorator(func):
            return pytest.mark.skip(reason="hypothesis not installed")(func)
        return decorator
    
    def settings(*args, **kwargs):
        def decorator(func):
            return func
        return decorator
    
    def assume(condition):
        pass
    
    class st:
        @staticmethod
        def text(*args, **kwargs):
            return None
        @staticmethod
        def integers(*args, **kwargs):
            return None
        @staticmethod
        def lists(*args, **kwargs):
            return None


class TestExceptionMetrics:
    """ExceptionMetrics 基本功能测试。"""

    def test_record_increments_count(self) -> None:
        """测试 record() 方法正确增加计数。"""
        from core.exceptions import ExceptionMetrics

        # 创建新实例用于测试（绕过单例）
        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        metrics.record("network", "core.http_clients")
        metrics.record("network", "core.http_clients")
        metrics.record("database", "core.persist_cache")

        counts = metrics.get_counts()
        assert counts["network"]["core.http_clients"] == 2
        assert counts["database"]["core.persist_cache"] == 1

    def test_get_counts_returns_copy(self) -> None:
        """测试 get_counts() 返回副本，不影响内部状态。"""
        from core.exceptions import ExceptionMetrics

        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        metrics.record("network", "test_module")
        counts = metrics.get_counts()

        # 修改返回值不应影响内部状态
        counts["network"]["test_module"] = 999
        assert metrics.get_counts()["network"]["test_module"] == 1

    def test_check_threshold_returns_true_when_exceeded(self) -> None:
        """测试 check_threshold() 在超过阈值时返回 True。"""
        from core.exceptions import ExceptionMetrics

        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        metrics.record("network", "module1")
        metrics.record("network", "module2")

        assert metrics.check_threshold("network", 2) is True
        assert metrics.check_threshold("network", 3) is False

    def test_check_threshold_with_empty_category(self) -> None:
        """测试 check_threshold() 对空类别返回 False。"""
        from core.exceptions import ExceptionMetrics

        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        assert metrics.check_threshold("", 1) is False
        assert metrics.check_threshold("nonexistent", 1) is False

    def test_get_total_by_category(self) -> None:
        """测试 get_total_by_category() 返回正确的总数。"""
        from core.exceptions import ExceptionMetrics

        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        metrics.record("network", "module1")
        metrics.record("network", "module2")
        metrics.record("network", "module1")

        assert metrics.get_total_by_category("network") == 3
        assert metrics.get_total_by_category("database") == 0

    def test_get_summary_structure(self) -> None:
        """测试 get_summary() 返回正确的结构。"""
        from core.exceptions import ExceptionMetrics

        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        metrics.record("network", "test_module")

        summary = metrics.get_summary()

        assert "last_reset" in summary
        assert "uptime_seconds" in summary
        assert "categories" in summary
        assert "network" in summary["categories"]
        assert summary["categories"]["network"]["total"] == 1
        assert "modules" in summary["categories"]["network"]
        assert "threshold_exceeded" in summary["categories"]["network"]

    def test_reset_clears_all_counts(self) -> None:
        """测试 reset() 清除所有计数。"""
        from core.exceptions import ExceptionMetrics

        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        metrics.record("network", "test_module")
        metrics.record("database", "test_module")

        metrics.reset()

        counts = metrics.get_counts()
        assert len(counts) == 0

    def test_singleton_pattern(self) -> None:
        """测试单例模式。"""
        from core.exceptions import ExceptionMetrics

        instance1 = ExceptionMetrics()
        instance2 = ExceptionMetrics()

        assert instance1 is instance2

    def test_record_handles_empty_strings(self) -> None:
        """测试 record() 处理空字符串。"""
        from core.exceptions import ExceptionMetrics

        metrics = ExceptionMetrics.__new__(ExceptionMetrics)
        metrics._init()

        metrics.record("", "")
        counts = metrics.get_counts()

        # 空字符串应被转换为 "unknown"
        assert "unknown" in counts
        assert "unknown" in counts["unknown"]

    def test_convenience_functions(self) -> None:
        """测试便捷函数。"""
        from core.exceptions import (
            exception_metrics,
            get_exception_counts,
            get_exception_summary,
            record_exception,
        )

        # 重置以确保干净状态
        exception_metrics.reset()

        record_exception("test_category", "test_module")

        counts = get_exception_counts()
        assert "test_category" in counts

        summary = get_exception_summary()
        assert "categories" in summary



# === Property-Based Tests ===

if HAS_HYPOTHESIS:

    class TestExceptionMetricsCountAccuracyProperty:
        """Property-based tests for exception metrics count accuracy.
        
        Feature: exception-handling-improvement, Property 7: 异常指标计数准确性
        Validates: Requirements 6.1
        """

        @settings(max_examples=100)
        @given(
            category=st.text(min_size=1, max_size=50, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_-.'
            )),
            module=st.text(min_size=1, max_size=100, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_-.'
            )),
        )
        def test_single_record_increments_by_one(
            self, category: str, module: str
        ):
            """
            Property 7: 异常指标计数准确性
            
            For any category and module, recording an exception should
            increment the count for that category/module by exactly 1.
            
            Validates: Requirements 6.1
            """
            from core.exceptions import ExceptionMetrics

            # 创建新实例用于测试（绕过单例）
            metrics = ExceptionMetrics.__new__(ExceptionMetrics)
            metrics._init()

            # 获取初始计数（应为 0）
            initial_counts = metrics.get_counts()
            initial_count = initial_counts.get(category, {}).get(module, 0)
            assert initial_count == 0, "Initial count should be 0"

            # 记录一次异常
            metrics.record(category, module)

            # 验证计数增加了 1
            new_counts = metrics.get_counts()
            new_count = new_counts.get(category, {}).get(module, 0)
            assert new_count == initial_count + 1, \
                f"Count should increase by 1: {initial_count} -> {new_count}"

        @settings(max_examples=100)
        @given(
            category=st.text(min_size=1, max_size=30, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_-.'
            )),
            module=st.text(min_size=1, max_size=50, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_-.'
            )),
            num_records=st.integers(min_value=1, max_value=50),
        )
        def test_multiple_records_increment_correctly(
            self, category: str, module: str, num_records: int
        ):
            """
            Property 7: 异常指标计数准确性
            
            For any category, module, and number of records N,
            recording N exceptions should result in count = N.
            
            Validates: Requirements 6.1
            """
            from core.exceptions import ExceptionMetrics

            metrics = ExceptionMetrics.__new__(ExceptionMetrics)
            metrics._init()

            # 记录 N 次异常
            for _ in range(num_records):
                metrics.record(category, module)

            # 验证计数等于 N
            counts = metrics.get_counts()
            actual_count = counts.get(category, {}).get(module, 0)
            assert actual_count == num_records, \
                f"Expected count {num_records}, got {actual_count}"

        @settings(max_examples=100)
        @given(
            category=st.text(min_size=1, max_size=30, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_-.'
            )),
            module=st.text(min_size=1, max_size=50, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_-.'
            )),
            num_records=st.integers(min_value=1, max_value=30),
        )
        def test_total_by_category_equals_sum(
            self, category: str, module: str, num_records: int
        ):
            """
            Property 7: 异常指标计数准确性
            
            For any category, get_total_by_category should return the
            sum of all module counts for that category.
            
            Validates: Requirements 6.1
            """
            from core.exceptions import ExceptionMetrics

            metrics = ExceptionMetrics.__new__(ExceptionMetrics)
            metrics._init()

            # 记录异常
            for _ in range(num_records):
                metrics.record(category, module)

            # 验证 get_total_by_category 返回正确的总数
            total = metrics.get_total_by_category(category)
            assert total == num_records, \
                f"Expected total {num_records}, got {total}"

        @settings(max_examples=100)
        @given(
            categories=st.lists(
                st.text(min_size=1, max_size=20, alphabet=st.characters(
                    whitelist_categories=('L', 'N'),
                    whitelist_characters='_'
                )),
                min_size=1,
                max_size=5,
                unique=True,
            ),
            module=st.text(min_size=1, max_size=30, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_'
            )),
        )
        def test_different_categories_counted_separately(
            self, categories: list, module: str
        ):
            """
            Property 7: 异常指标计数准确性
            
            For any set of distinct categories, each category's count
            should be independent of other categories.
            
            Validates: Requirements 6.1
            """
            from core.exceptions import ExceptionMetrics

            metrics = ExceptionMetrics.__new__(ExceptionMetrics)
            metrics._init()

            # 为每个类别记录不同数量的异常
            expected_counts = {}
            for i, category in enumerate(categories):
                count = i + 1  # 1, 2, 3, ...
                expected_counts[category] = count
                for _ in range(count):
                    metrics.record(category, module)

            # 验证每个类别的计数独立且正确
            actual_counts = metrics.get_counts()
            for category, expected in expected_counts.items():
                actual = actual_counts.get(category, {}).get(module, 0)
                assert actual == expected, \
                    f"Category '{category}': expected {expected}, got {actual}"

        @settings(max_examples=100)
        @given(
            category=st.text(min_size=1, max_size=20, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_'
            )),
            modules=st.lists(
                st.text(min_size=1, max_size=30, alphabet=st.characters(
                    whitelist_categories=('L', 'N'),
                    whitelist_characters='_.'
                )),
                min_size=1,
                max_size=5,
                unique=True,
            ),
        )
        def test_different_modules_counted_separately(
            self, category: str, modules: list
        ):
            """
            Property 7: 异常指标计数准确性
            
            For any set of distinct modules within the same category,
            each module's count should be independent.
            
            Validates: Requirements 6.1
            """
            from core.exceptions import ExceptionMetrics

            metrics = ExceptionMetrics.__new__(ExceptionMetrics)
            metrics._init()

            # 为每个模块记录不同数量的异常
            expected_counts = {}
            for i, module in enumerate(modules):
                count = i + 1
                expected_counts[module] = count
                for _ in range(count):
                    metrics.record(category, module)

            # 验证每个模块的计数独立且正确
            actual_counts = metrics.get_counts()
            for module, expected in expected_counts.items():
                actual = actual_counts.get(category, {}).get(module, 0)
                assert actual == expected, \
                    f"Module '{module}': expected {expected}, got {actual}"

            # 验证类别总数等于所有模块计数之和
            expected_total = sum(expected_counts.values())
            actual_total = metrics.get_total_by_category(category)
            assert actual_total == expected_total, \
                f"Total: expected {expected_total}, got {actual_total}"

        @settings(max_examples=100)
        @given(
            category=st.text(min_size=1, max_size=20, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_'
            )),
            module=st.text(min_size=1, max_size=30, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_'
            )),
            threshold=st.integers(min_value=1, max_value=20),
        )
        def test_threshold_check_accuracy(
            self, category: str, module: str, threshold: int
        ):
            """
            Property 7: 异常指标计数准确性
            
            For any threshold T, check_threshold should return True
            if and only if total count >= T.
            
            Validates: Requirements 6.1
            """
            from core.exceptions import ExceptionMetrics

            metrics = ExceptionMetrics.__new__(ExceptionMetrics)
            metrics._init()

            # 记录 threshold - 1 次，应该返回 False
            for _ in range(threshold - 1):
                metrics.record(category, module)
            
            assert metrics.check_threshold(category, threshold) is False, \
                f"Should be False with {threshold - 1} records (threshold={threshold})"

            # 再记录 1 次，应该返回 True
            metrics.record(category, module)
            
            assert metrics.check_threshold(category, threshold) is True, \
                f"Should be True with {threshold} records (threshold={threshold})"

        @settings(max_examples=100)
        @given(
            category=st.text(min_size=1, max_size=20, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_'
            )),
            module=st.text(min_size=1, max_size=30, alphabet=st.characters(
                whitelist_categories=('L', 'N'),
                whitelist_characters='_'
            )),
            num_records=st.integers(min_value=1, max_value=20),
        )
        def test_reset_clears_all_counts(
            self, category: str, module: str, num_records: int
        ):
            """
            Property 7: 异常指标计数准确性
            
            For any recorded exceptions, reset() should clear all counts
            to 0.
            
            Validates: Requirements 6.1
            """
            from core.exceptions import ExceptionMetrics

            metrics = ExceptionMetrics.__new__(ExceptionMetrics)
            metrics._init()

            # 记录一些异常
            for _ in range(num_records):
                metrics.record(category, module)

            # 验证有记录
            assert metrics.get_total_by_category(category) == num_records

            # 重置
            metrics.reset()

            # 验证计数被清除
            assert metrics.get_total_by_category(category) == 0
            assert len(metrics.get_counts()) == 0
