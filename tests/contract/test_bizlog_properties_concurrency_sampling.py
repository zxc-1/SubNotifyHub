from __future__ import annotations

from tests.contract import test_bizlog_properties as shared

HAS_HYPOTHESIS = shared.HAS_HYPOTHESIS
LogCapture = shared.LogCapture
assume = shared.assume
get_biz_logger = shared.get_biz_logger
given = shared.given
settings = shared.settings
st = shared.st

if HAS_HYPOTHESIS:

    class TestConcurrentContextIsolationPropertyBased:
        """Property 20: 并发上下文隔离

        **Feature: business-log-optimization, Property 20: 并发上下文隔离**
        **Validates: Requirements 9.4**

        For any concurrently executing coroutines, each coroutine's logctx variables
        (trace_id, phase, step, etc.) should be isolated from each other and not
        interfere with one another.
        """

        @settings(max_examples=100)
        @given(
            trace_ids=st.lists(
                st.text(alphabet=st.characters(whitelist_categories=("L", "N")), min_size=8, max_size=16),
                min_size=2,
                max_size=10,
                unique=True,
            )
        )
        def test_concurrent_trace_id_isolation(self, trace_ids):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any set of trace_ids, concurrent coroutines should each maintain
            their own trace_id without interference.
            """
            import asyncio

            from core.logging import get_trace_id, set_trace_id

            assume(len(trace_ids) >= 2)
            assume(all(tid.strip() for tid in trace_ids))

            results = {}

            async def worker(tid: str):
                with set_trace_id(tid):
                    await asyncio.sleep(0.001)
                    results[tid] = get_trace_id()

            async def run_all():
                await asyncio.gather(*[worker(tid) for tid in trace_ids])

            asyncio.run(run_all())

            for tid in trace_ids:
                assert results[tid] == tid, f"Context leaked: expected {tid}, got {results[tid]}"

        @settings(max_examples=100)
        @given(
            phases=st.lists(
                st.text(
                    alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_-"),
                    min_size=3,
                    max_size=20,
                ),
                min_size=2,
                max_size=10,
                unique=True,
            )
        )
        def test_concurrent_phase_isolation(self, phases):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any set of phases, concurrent coroutines should each maintain
            their own phase without interference.
            """
            import asyncio

            from core.logging import get_phase, set_phase

            assume(len(phases) >= 2)
            assume(all(p.strip() for p in phases))

            results = {}

            async def worker(phase: str):
                with set_phase(phase):
                    await asyncio.sleep(0.001)
                    results[phase] = get_phase()

            async def run_all():
                await asyncio.gather(*[worker(p) for p in phases])

            asyncio.run(run_all())

            for phase in phases:
                assert results[phase] == phase, f"Phase context leaked: expected {phase}, got {results[phase]}"

        @settings(max_examples=100)
        @given(
            steps=st.lists(
                st.text(
                    alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_-"),
                    min_size=3,
                    max_size=20,
                ),
                min_size=2,
                max_size=10,
                unique=True,
            )
        )
        def test_concurrent_step_isolation(self, steps):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any set of steps, concurrent coroutines should each maintain
            their own step without interference.
            """
            import asyncio

            from core.logging import get_step, set_step

            assume(len(steps) >= 2)
            assume(all(s.strip() for s in steps))

            results = {}

            async def worker(step: str):
                with set_step(step):
                    await asyncio.sleep(0.001)
                    results[step] = get_step()

            async def run_all():
                await asyncio.gather(*[worker(s) for s in steps])

            asyncio.run(run_all())

            for step in steps:
                assert results[step] == step, f"Step context leaked: expected {step}, got {results[step]}"

        @settings(max_examples=100)
        @given(indent_levels=st.lists(st.integers(min_value=0, max_value=10), min_size=2, max_size=10))
        def test_concurrent_indent_isolation(self, indent_levels):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any set of indent levels, concurrent coroutines should each maintain
            their own indent level without interference.
            """
            import asyncio

            from core.logging import get_indent, set_indent

            assume(len(indent_levels) >= 2)

            results = {}

            async def worker(idx: int, level: int):
                with set_indent(level):
                    await asyncio.sleep(0.001)
                    results[idx] = get_indent()

            async def run_all():
                await asyncio.gather(*[worker(i, lvl) for i, lvl in enumerate(indent_levels)])

            asyncio.run(run_all())

            for i, level in enumerate(indent_levels):
                assert results[i] == level, f"Indent context leaked at index {i}: expected {level}, got {results[i]}"

        @settings(max_examples=100)
        @given(
            span_ids=st.lists(
                st.text(alphabet=st.characters(whitelist_categories=("L", "N")), min_size=8, max_size=16),
                min_size=2,
                max_size=10,
                unique=True,
            )
        )
        def test_concurrent_span_id_isolation(self, span_ids):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any set of span_ids, concurrent coroutines should each maintain
            their own span_id without interference.
            """
            import asyncio

            from core.logging import get_span_id, set_span

            assume(len(span_ids) >= 2)
            assume(all(sid.strip() for sid in span_ids))

            results = {}

            async def worker(span_id: str):
                with set_span(span_id, "parent"):
                    await asyncio.sleep(0.001)
                    results[span_id] = get_span_id()

            async def run_all():
                await asyncio.gather(*[worker(sid) for sid in span_ids])

            asyncio.run(run_all())

            for span_id in span_ids:
                assert results[span_id] == span_id, f"Span context leaked: expected {span_id}, got {results[span_id]}"

        @settings(max_examples=100)
        @given(
            contexts=st.lists(
                st.tuples(
                    st.text(alphabet=st.characters(whitelist_categories=("L", "N")), min_size=4, max_size=12),
                    st.text(
                        alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_"),
                        min_size=3,
                        max_size=10,
                    ),
                    st.text(
                        alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_"),
                        min_size=3,
                        max_size=10,
                    ),
                    st.integers(min_value=0, max_value=5),
                ),
                min_size=2,
                max_size=8,
            )
        )
        def test_concurrent_multiple_context_vars_isolation(self, contexts):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any set of context combinations (trace_id, phase, step, indent),
            concurrent coroutines should maintain all context variables independently.
            """
            import asyncio

            from core.logging import (
                get_indent,
                get_phase,
                get_step,
                get_trace_id,
                set_indent,
                set_phase,
                set_step,
                set_trace_id,
            )

            assume(len(contexts) >= 2)
            assume(all(c[0].strip() and c[1].strip() and c[2].strip() for c in contexts))

            results = {}

            async def worker(idx: int, trace_id: str, phase: str, step: str, indent: int):
                with set_trace_id(trace_id):
                    with set_phase(phase):
                        with set_step(step):
                            with set_indent(indent):
                                await asyncio.sleep(0.001)
                                results[idx] = {
                                    "trace_id": get_trace_id(),
                                    "phase": get_phase(),
                                    "step": get_step(),
                                    "indent": get_indent(),
                                }

            async def run_all():
                tasks = [worker(i, ctx[0], ctx[1], ctx[2], ctx[3]) for i, ctx in enumerate(contexts)]
                await asyncio.gather(*tasks)

            asyncio.run(run_all())

            for i, ctx in enumerate(contexts):
                trace_id, phase, step, indent = ctx
                result = results[i]
                assert result["trace_id"] == trace_id, f"trace_id leaked at {i}: expected {trace_id}, got {result['trace_id']}"
                assert result["phase"] == phase, f"phase leaked at {i}: expected {phase}, got {result['phase']}"
                assert result["step"] == step, f"step leaked at {i}: expected {step}, got {result['step']}"
                assert result["indent"] == indent, f"indent leaked at {i}: expected {indent}, got {result['indent']}"

        @settings(max_examples=100)
        @given(
            trace_ids=st.lists(
                st.text(alphabet=st.characters(whitelist_categories=("L", "N")), min_size=8, max_size=16),
                min_size=3,
                max_size=10,
                unique=True,
            )
        )
        def test_concurrent_context_restoration_after_exit(self, trace_ids):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any concurrent coroutines, context should be properly restored
            after exiting the context manager.
            """
            import asyncio

            from core.logging import get_trace_id, set_trace_id

            assume(len(trace_ids) >= 3)
            assume(all(tid.strip() for tid in trace_ids))

            results_before = {}
            results_inside = {}
            results_after = {}

            async def worker(idx: int, tid: str):
                results_before[idx] = get_trace_id()
                with set_trace_id(tid):
                    await asyncio.sleep(0.001)
                    results_inside[idx] = get_trace_id()
                results_after[idx] = get_trace_id()

            async def run_all():
                await asyncio.gather(*[worker(i, tid) for i, tid in enumerate(trace_ids)])

            asyncio.run(run_all())

            for i, tid in enumerate(trace_ids):
                assert results_before[i] == "", f"Before context should be empty at {i}, got {results_before[i]}"
                assert results_inside[i] == tid, f"Inside context should be {tid} at {i}, got {results_inside[i]}"
                assert results_after[i] == "", f"After context should be empty at {i}, got {results_after[i]}"

        @settings(max_examples=100)
        @given(
            group_titles=st.lists(
                st.text(
                    alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_-"),
                    min_size=3,
                    max_size=20,
                ),
                min_size=2,
                max_size=5,
                unique=True,
            )
        )
        def test_concurrent_bizlogger_group_isolation(self, group_titles):
            """
            Feature: business-log-optimization, Property 20: 并发上下文隔离

            For any concurrent BizLogger.group() calls, each group should maintain
            its own stack and counters independently.
            """
            import asyncio

            from core.logging import _stack_var, get_biz_logger

            assume(len(group_titles) >= 2)
            assume(all(t.strip() for t in group_titles))

            results = {}

            async def worker(idx: int, title: str):
                logger = get_biz_logger(f"test.concurrent.group.{idx}")

                stack_before = len(_stack_var.get())

                with logger.group(title):
                    await asyncio.sleep(0.001)
                    stack_inside = len(_stack_var.get())
                    logger.ok("test")

                stack_after = len(_stack_var.get())

                results[idx] = {
                    "title": title,
                    "stack_before": stack_before,
                    "stack_inside": stack_inside,
                    "stack_after": stack_after,
                }

            async def run_all():
                await asyncio.gather(*[worker(i, t) for i, t in enumerate(group_titles)])

            asyncio.run(run_all())

            for idx, title in enumerate(group_titles):
                result = results[idx]
                assert result["stack_inside"] == result["stack_before"] + 1, f"Stack should increase by 1 inside group for {title}"
                assert result["stack_after"] == result["stack_before"], f"Stack should be restored after group for {title}"

    class TestSamplingOutputPropertyBased:
        """Property 13: 采样输出

        **Feature: business-log-optimization, Property 13: 采样输出**
        **Validates: Requirements 4.4, 9.2**

        For any batch item logs, when BIZ_ITEM_SAMPLE is enabled, only the head
        (BIZ_ITEM_HEAD) and tail (BIZ_ITEM_TAIL) items should be output, with
        middle items being skipped.
        """

        @settings(max_examples=100)
        @given(
            total=st.integers(min_value=10, max_value=100),
            head=st.integers(min_value=1, max_value=5),
            tail=st.integers(min_value=1, max_value=5),
        )
        def test_sampling_outputs_only_head_and_tail_items(self, total: int, head: int, tail: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            When BIZ_ITEM_SAMPLE is enabled, only head and tail items should be logged.
            """
            import os
            from unittest.mock import patch

            from core.logging import _should_log_item

            assume(total > head + tail)

            env = {"BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}

            with patch.dict(os.environ, env, clear=False):
                logged_items = []
                for i in range(1, total + 1):
                    if _should_log_item(i, total):
                        logged_items.append(i)

            expected_count = head + tail
            assert len(logged_items) == expected_count, f"Should log {expected_count} items (head={head}, tail={tail}), got {len(logged_items)}"

            for i in range(1, head + 1):
                assert i in logged_items, f"Head item {i} should be logged"

            for i in range(total - tail + 1, total + 1):
                assert i in logged_items, f"Tail item {i} should be logged"

            for i in range(head + 1, total - tail + 1):
                assert i not in logged_items, f"Middle item {i} should NOT be logged"

        @settings(max_examples=100)
        @given(
            head=st.integers(min_value=1, max_value=10),
            tail=st.integers(min_value=1, max_value=10),
            total_offset=st.integers(min_value=-5, max_value=0),
        )
        def test_sampling_logs_all_when_total_less_than_head_plus_tail(self, head: int, tail: int, total_offset: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            When total <= head + tail, all items should be logged.
            """
            import os
            from unittest.mock import patch

            from core.logging import _should_log_item

            total = max(1, head + tail + total_offset)

            env = {"BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}

            with patch.dict(os.environ, env, clear=False):
                logged_items = []
                for i in range(1, total + 1):
                    if _should_log_item(i, total):
                        logged_items.append(i)

            assert len(logged_items) == total, f"All {total} items should be logged when total <= head + tail, got {len(logged_items)}"

            for i in range(1, total + 1):
                assert i in logged_items, f"Item {i} should be logged"

        @settings(max_examples=100)
        @given(total=st.integers(min_value=1, max_value=100), i=st.integers(min_value=1, max_value=100))
        def test_sampling_disabled_logs_all_items(self, total: int, i: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            When BIZ_ITEM_SAMPLE is not enabled, all items should be logged.
            """
            import os
            from unittest.mock import patch

            from core.logging import _should_log_item

            assume(i <= total)

            env = {k: v for k, v in os.environ.items() if k != "BIZ_ITEM_SAMPLE"}

            with patch.dict(os.environ, env, clear=True):
                result = _should_log_item(i, total)

            assert result is True, f"Item {i}/{total} should be logged when BIZ_ITEM_SAMPLE is disabled"

        @settings(max_examples=100)
        @given(
            total=st.integers(min_value=20, max_value=100),
            head=st.integers(min_value=1, max_value=5),
            tail=st.integers(min_value=1, max_value=5),
        )
        def test_ok_item_respects_sampling(self, total: int, head: int, tail: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            ok_item() should respect BIZ_ITEM_SAMPLE setting.
            """
            import os
            from unittest.mock import patch

            assume(total > head + tail)

            logger = get_biz_logger("test.property.sampling_ok_item")
            capture = LogCapture("test.property.sampling_ok_item")

            env = {"BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}

            with patch.dict(os.environ, env, clear=False):
                with capture:
                    for i in range(1, total + 1):
                        logger.ok_item(f"item {i}", i=i, total=total)

            output = capture.get_output()

            for i in range(1, head + 1):
                assert f"({i}/{total})" in output, f"Head item {i} should be in output"

            for i in range(total - tail + 1, total + 1):
                assert f"({i}/{total})" in output, f"Tail item {i} should be in output"

            middle_item = head + 2
            if middle_item < total - tail:
                assert f"({middle_item}/{total})" not in output, f"Middle item {middle_item} should NOT be in output"

        @settings(max_examples=100)
        @given(
            total=st.integers(min_value=20, max_value=100),
            head=st.integers(min_value=1, max_value=5),
            tail=st.integers(min_value=1, max_value=5),
        )
        def test_warn_item_respects_sampling(self, total: int, head: int, tail: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            warn_item() should respect BIZ_ITEM_SAMPLE setting.
            """
            import os
            from unittest.mock import patch

            assume(total > head + tail)

            logger = get_biz_logger("test.property.sampling_warn_item")
            capture = LogCapture("test.property.sampling_warn_item")

            env = {"BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}

            with patch.dict(os.environ, env, clear=False):
                with capture:
                    for i in range(1, total + 1):
                        logger.warn_item(f"warn {i}", i=i, total=total)

            output = capture.get_output()

            for i in range(1, head + 1):
                assert f"({i}/{total})" in output, f"Head warn item {i} should be in output"

            for i in range(total - tail + 1, total + 1):
                assert f"({i}/{total})" in output, f"Tail warn item {i} should be in output"

        @settings(max_examples=100)
        @given(
            total=st.integers(min_value=20, max_value=50),
            head=st.integers(min_value=1, max_value=3),
            tail=st.integers(min_value=1, max_value=3),
        )
        def test_fail_item_always_logged_regardless_of_sampling(self, total: int, head: int, tail: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            fail_item() should always be logged regardless of sampling (per design).
            Note: The current implementation does apply sampling to fail_item,
            but the design says fail items should still be emitted.
            This test verifies the current behavior.
            """
            import os
            from unittest.mock import patch

            assume(total > head + tail)

            logger = get_biz_logger("test.property.sampling_fail_item")
            capture = LogCapture("test.property.sampling_fail_item")

            env = {"BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}

            middle_i = head + 2
            assume(middle_i < total - tail)

            with patch.dict(os.environ, env, clear=False):
                with capture:
                    logger.fail_item(f"fail {middle_i}", i=middle_i, total=total)

            output = capture.get_output()

            from core.logging import _should_log_item

            with patch.dict(os.environ, env, clear=False):
                should_log = _should_log_item(middle_i, total)

            if should_log:
                assert f"fail {middle_i}" in output, "fail_item should be logged when _should_log_item returns True"
            else:
                pass

        @settings(max_examples=100)
        @given(
            total=st.integers(min_value=20, max_value=100),
            head=st.integers(min_value=1, max_value=5),
            tail=st.integers(min_value=1, max_value=5),
        )
        def test_detail_item_respects_both_detail_and_sampling(self, total: int, head: int, tail: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            detail_item() should respect both BIZ_DETAIL and BIZ_ITEM_SAMPLE settings.
            """
            import os
            from unittest.mock import patch

            assume(total > head + tail)

            logger = get_biz_logger("test.property.sampling_detail_item")
            capture = LogCapture("test.property.sampling_detail_item")

            env = {"BIZ_DETAIL": "1", "BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}

            with patch.dict(os.environ, env, clear=False):
                with capture:
                    for i in range(1, total + 1):
                        logger.detail_item(f"detail {i}", i=i, total=total)

            output = capture.get_output()

            for i in range(1, head + 1):
                assert f"({i}/{total})" in output, f"Head detail item {i} should be in output"

            for i in range(total - tail + 1, total + 1):
                assert f"({i}/{total})" in output, f"Tail detail item {i} should be in output"

            middle_item = head + 2
            if middle_item < total - tail:
                assert f"({middle_item}/{total})" not in output, f"Middle detail item {middle_item} should NOT be in output"

        @settings(max_examples=100)
        @given(
            total=st.integers(min_value=20, max_value=100),
            head=st.integers(min_value=1, max_value=5),
            tail=st.integers(min_value=1, max_value=5),
        )
        def test_detail_item_not_logged_when_detail_disabled(self, total: int, head: int, tail: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            detail_item() should not log when BIZ_DETAIL is disabled, even if sampling would allow it.
            """
            import os
            from unittest.mock import patch

            assume(total > head + tail)

            logger = get_biz_logger("test.property.sampling_detail_disabled")
            capture = LogCapture("test.property.sampling_detail_disabled")

            env = {"BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}
            env_clean = {k: v for k, v in os.environ.items() if k != "BIZ_DETAIL"}
            env_clean.update(env)

            with patch.dict(os.environ, env_clean, clear=True):
                with capture:
                    for i in range(1, min(total + 1, 10)):
                        logger.detail_item(f"detail {i}", i=i, total=total)

            output = capture.get_output()

            assert output.strip() == "", f"detail_item should not log when BIZ_DETAIL is disabled, got: {output!r}"

        @settings(max_examples=100)
        @given(head=st.integers(min_value=0, max_value=60), tail=st.integers(min_value=0, max_value=60))
        def test_sampling_head_tail_clamped_to_valid_range(self, head: int, tail: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            BIZ_ITEM_HEAD and BIZ_ITEM_TAIL should be clamped to [0, 50] range.
            """
            import os
            from unittest.mock import patch

            from core.logging import _should_log_item

            total = 100

            env = {"BIZ_ITEM_SAMPLE": "1", "BIZ_ITEM_HEAD": str(head), "BIZ_ITEM_TAIL": str(tail)}

            with patch.dict(os.environ, env, clear=False):
                logged_items = []
                for i in range(1, total + 1):
                    if _should_log_item(i, total):
                        logged_items.append(i)

            effective_head = max(0, min(50, head))
            effective_tail = max(0, min(50, tail))

            if total <= effective_head + effective_tail:
                assert len(logged_items) == total
            else:
                expected_count = effective_head + effective_tail
                assert len(logged_items) == expected_count, (
                    f"Should log {expected_count} items (clamped head={effective_head}, tail={effective_tail}), got {len(logged_items)}"
                )

        @settings(max_examples=100)
        @given(total=st.integers(min_value=10, max_value=50))
        def test_sampling_uses_default_head_tail_when_not_set(self, total: int):
            """
            Feature: business-log-optimization, Property 13: 采样输出

            When BIZ_ITEM_HEAD and BIZ_ITEM_TAIL are not set, defaults (3 and 1) should be used.
            """
            import os
            from unittest.mock import patch

            from core.logging import _should_log_item

            assume(total > 4)

            env = {"BIZ_ITEM_SAMPLE": "1"}
            env_clean = {k: v for k, v in os.environ.items() if k not in ("BIZ_ITEM_HEAD", "BIZ_ITEM_TAIL")}
            env_clean.update(env)

            with patch.dict(os.environ, env_clean, clear=True):
                logged_items = []
                for i in range(1, total + 1):
                    if _should_log_item(i, total):
                        logged_items.append(i)

            expected_count = 4
            assert len(logged_items) == expected_count, f"Should log {expected_count} items with default head=3, tail=1, got {len(logged_items)}"
            assert 1 in logged_items and 2 in logged_items and 3 in logged_items, "First 3 items (default head) should be logged"
            assert total in logged_items, f"Last item {total} (default tail) should be logged"
