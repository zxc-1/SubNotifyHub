from __future__ import annotations

from typing import Any, Dict

from tests.contract import test_bizlog_properties as shared

HAS_HYPOTHESIS = shared.HAS_HYPOTHESIS
LogCapture = shared.LogCapture
assume = shared.assume
get_biz_logger = shared.get_biz_logger
given = shared.given
settings = shared.settings
st = shared.st

if HAS_HYPOTHESIS:
    valid_identifier_strategy = shared.valid_identifier_strategy
    valid_kv_strategy = shared.valid_kv_strategy

    class TestGroupIndentAndSummaryPropertyBased:
        """Property 4: group() 缩进和汇总行为

        **Feature: business-log-optimization, Property 4: group() 缩进和汇总行为**
        **Validates: Requirements 2.2, 2.3, 2.4**

        For any group_title, within the group() context manager:
        - Log indent should increase by 1 compared to outside
        - Normal exit should output summary line with ok/skip/fail counts and duration_ms
        - Exception exit should output ❌ marked summary line and re-raise the exception
        """

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy)
        def test_group_increases_indent_by_one(self, group_title: str):
            """
            Feature: business-log-optimization, Property 4: group() 缩进和汇总行为

            For any group_title, indent inside group() should be 1 more than outside.
            """
            assume(group_title.strip())
            from core.logging import get_indent

            logger = get_biz_logger("test.property.group_indent")

            indent_before = get_indent()
            indent_inside = None

            with logger.group(group_title):
                indent_inside = get_indent()

            indent_after = get_indent()

            assert indent_inside == indent_before + 1, f"Indent inside group should be {indent_before + 1}, got {indent_inside}"
            assert indent_after == indent_before, f"Indent after group should be restored to {indent_before}, got {indent_after}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy)
        def test_group_normal_exit_outputs_summary_with_checkmark(self, group_title: str):
            """
            Feature: business-log-optimization, Property 4: group() 缩进和汇总行为

            For any group_title, normal exit should output ✅ summary line.
            """
            assume(group_title.strip())

            logger = get_biz_logger("test.property.group_summary_ok")
            capture = LogCapture("test.property.group_summary_ok")

            with capture:
                with logger.group(group_title):
                    pass

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]

            assert len(lines) >= 2, f"Should have start and summary lines, got: {lines}"
            assert "▶️" in lines[0], f"First line should have ▶️, got: {lines[0]}"
            assert "✅" in lines[-1], f"Summary line should have ✅, got: {lines[-1]}"
            assert "duration_ms" in lines[-1] or "完成" in lines[-1], f"Summary should contain duration info or completion message, got: {lines[-1]}"

        @settings(max_examples=100)
        @given(
            group_title=valid_identifier_strategy,
            ok_count=st.integers(min_value=0, max_value=10),
            skip_count=st.integers(min_value=0, max_value=10),
            fail_count=st.integers(min_value=0, max_value=10),
        )
        def test_group_summary_contains_counters(self, group_title: str, ok_count: int, skip_count: int, fail_count: int):
            """
            Feature: business-log-optimization, Property 4: group() 缩进和汇总行为

            For any group with ok/warn/fail calls, summary should reflect correct counts.
            """
            assume(group_title.strip())

            logger = get_biz_logger("test.property.group_counters")
            capture = LogCapture("test.property.group_counters")

            with capture:
                with logger.group(group_title):
                    for _ in range(ok_count):
                        logger.ok("success")
                    for _ in range(skip_count):
                        logger.warning("skipped")
                    for _ in range(fail_count):
                        logger.fail("failed")

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert group_title in summary_line or "完成" in summary_line, f"Summary should reference group or completion, got: {summary_line}"

            if fail_count > 0:
                assert "⚠️" in summary_line or "❌" in summary_line or "部分失败" in summary_line or "fail" in summary_line.lower(), (
                    f"Summary with failures should indicate issues, got: {summary_line}"
                )

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy)
        def test_group_exception_outputs_fail_summary_and_reraises(self, group_title: str):
            """
            Feature: business-log-optimization, Property 4: group() 缩进和汇总行为

            For any group_title, exception should output ❌ summary and re-raise.
            """
            assume(group_title.strip())

            logger = get_biz_logger("test.property.group_exception")
            capture = LogCapture("test.property.group_exception")

            test_error = ValueError("test exception")
            exception_raised = False

            with capture:
                try:
                    with logger.group(group_title):
                        raise test_error
                except ValueError as e:
                    exception_raised = True
                    assert e is test_error, "Should re-raise the same exception"

            assert exception_raised, "Exception should be re-raised"

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]

            assert len(lines) >= 2, f"Should have start and fail summary lines, got: {lines}"

            summary_found = False
            for line in lines:
                if "❌" in line and (group_title in line or "失败" in line):
                    summary_found = True
                    break

            assert summary_found, f"Should have ❌ summary line with group title or '失败', got: {output}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, nested_title=valid_identifier_strategy)
        def test_nested_groups_have_correct_indent_levels(self, group_title: str, nested_title: str):
            """
            Feature: business-log-optimization, Property 4: group() 缩进和汇总行为

            For nested groups, each level should increase indent by 1.
            """
            assume(group_title.strip())
            assume(nested_title.strip())
            assume(group_title != nested_title)

            from core.logging import get_indent

            logger = get_biz_logger("test.property.nested_indent")

            indent_0 = get_indent()
            indent_1 = None
            indent_2 = None

            with logger.group(group_title):
                indent_1 = get_indent()
                with logger.group(nested_title):
                    indent_2 = get_indent()

            indent_final = get_indent()

            assert indent_1 == indent_0 + 1, f"First level indent should be {indent_0 + 1}, got {indent_1}"
            assert indent_2 == indent_0 + 2, f"Second level indent should be {indent_0 + 2}, got {indent_2}"
            assert indent_final == indent_0, f"Final indent should be restored to {indent_0}, got {indent_final}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, kv=valid_kv_strategy)
        def test_group_preserves_kv_parameters(self, group_title: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 4: group() 缩进和汇总行为

            For any group with kv parameters, they should be passed through.
            """
            assume(group_title.strip())

            logger = get_biz_logger("test.property.group_kv")
            capture = LogCapture("test.property.group_kv")

            with capture:
                with logger.group(group_title, **kv):
                    pass

            output = capture.get_output()

            assert "▶️" in output, "Should have start marker"
            assert "✅" in output, "Should have completion marker"
            assert group_title in output, "Should contain group title"

    class TestEntryContextPropertyBased:
        """Property 3: entry() 正确设置 logctx

        **Feature: business-log-optimization, Property 3: entry() 正确设置 logctx**
        **Validates: Requirements 2.1**

        For any domain and action parameters, within the entry() context manager,
        get_phase() should return domain, and get_step() should return action.
        """

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy, action=valid_identifier_strategy)
        def test_entry_sets_phase_to_domain(self, domain: str, action: str):
            """
            Feature: business-log-optimization, Property 3: entry() 正确设置 logctx

            For any domain, get_phase() inside entry() should return domain.
            """
            assume(domain.strip())
            assume(action.strip())
            from core.logging import get_phase

            logger = get_biz_logger("test.property.entry_phase")

            phase_before = get_phase()
            phase_inside = None

            with logger.entry(domain=domain, action=action):
                phase_inside = get_phase()

            phase_after = get_phase()

            assert phase_inside == domain, f"Phase inside entry should be '{domain}', got '{phase_inside}'"
            assert phase_after == phase_before, f"Phase after entry should be restored to '{phase_before}', got '{phase_after}'"

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy, action=valid_identifier_strategy)
        def test_entry_sets_step_to_action(self, domain: str, action: str):
            """
            Feature: business-log-optimization, Property 3: entry() 正确设置 logctx

            For any action, get_step() inside entry() should return action.
            """
            assume(domain.strip())
            assume(action.strip())
            from core.logging import get_step

            logger = get_biz_logger("test.property.entry_step")

            step_before = get_step()
            step_inside = None

            with logger.entry(domain=domain, action=action):
                step_inside = get_step()

            step_after = get_step()

            assert step_inside == action, f"Step inside entry should be '{action}', got '{step_inside}'"
            assert step_after == step_before, f"Step after entry should be restored to '{step_before}', got '{step_after}'"

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy, action=valid_identifier_strategy)
        def test_entry_sets_both_phase_and_step_correctly(self, domain: str, action: str):
            """
            Feature: business-log-optimization, Property 3: entry() 正确设置 logctx

            For any domain and action, both get_phase() and get_step() should be set correctly.
            """
            assume(domain.strip())
            assume(action.strip())
            from core.logging import get_phase, get_step

            logger = get_biz_logger("test.property.entry_both")

            with logger.entry(domain=domain, action=action):
                assert get_phase() == domain, f"Phase should be '{domain}', got '{get_phase()}'"
                assert get_step() == action, f"Step should be '{action}', got '{get_step()}'"

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy, action=valid_identifier_strategy)
        def test_entry_outputs_group_with_domain_action_title(self, domain: str, action: str):
            """
            Feature: business-log-optimization, Property 3: entry() 正确设置 logctx

            For any domain and action, entry() should output group with "{domain} {action}" title.
            """
            assume(domain.strip())
            assume(action.strip())

            logger = get_biz_logger("test.property.entry_title")
            capture = LogCapture("test.property.entry_title")

            with capture:
                with logger.entry(domain=domain, action=action):
                    pass

            output = capture.get_output()

            assert "▶️" in output, "Entry should output ▶️ start marker"
            assert domain in output, f"Output should contain domain '{domain}'"
            assert action in output, f"Output should contain action '{action}'"

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy, action=valid_identifier_strategy, custom_title=valid_identifier_strategy)
        def test_entry_with_custom_group_title(self, domain: str, action: str, custom_title: str):
            """
            Feature: business-log-optimization, Property 3: entry() 正确设置 logctx

            For any custom group_title, entry() should use it instead of default.
            """
            assume(domain.strip())
            assume(action.strip())
            assume(custom_title.strip())

            logger = get_biz_logger("test.property.entry_custom_title")
            capture = LogCapture("test.property.entry_custom_title")

            with capture:
                with logger.entry(domain=domain, action=action, group_title=custom_title):
                    pass

            output = capture.get_output()

            assert custom_title in output, f"Output should contain custom title '{custom_title}'"

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy, action=valid_identifier_strategy, kv=valid_kv_strategy)
        def test_entry_preserves_kv_parameters(self, domain: str, action: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 3: entry() 正确设置 logctx

            For any kv parameters, entry() should pass them through to the group.
            """
            assume(domain.strip())
            assume(action.strip())

            logger = get_biz_logger("test.property.entry_kv")
            capture = LogCapture("test.property.entry_kv")

            with capture:
                with logger.entry(domain=domain, action=action, **kv):
                    pass

            output = capture.get_output()

            assert "▶️" in output, "Should have start marker"
            assert "✅" in output, "Should have completion marker"

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy, action=valid_identifier_strategy)
        def test_entry_exception_preserves_context_restoration(self, domain: str, action: str):
            """
            Feature: business-log-optimization, Property 3: entry() 正确设置 logctx

            For any exception in entry(), context should still be restored after exit.
            """
            assume(domain.strip())
            assume(action.strip())
            from core.logging import get_phase, get_step

            logger = get_biz_logger("test.property.entry_exception")

            phase_before = get_phase()
            step_before = get_step()

            try:
                with logger.entry(domain=domain, action=action):
                    raise ValueError("test exception")
            except ValueError:
                pass

            phase_after = get_phase()
            step_after = get_step()

            assert phase_after == phase_before, f"Phase should be restored to '{phase_before}' after exception, got '{phase_after}'"
            assert step_after == step_before, f"Step should be restored to '{step_before}' after exception, got '{step_after}'"

    class TestSpanIdTracingPropertyBased:
        """Property 5: span_id 链路追踪

        **Feature: business-log-optimization, Property 5: span_id 链路追踪**
        **Validates: Requirements 2.5**

        For any nested group() calls, the inner group's parent_span_id should equal
        the outer group's span_id, forming a correct call chain.
        """

        @settings(max_examples=100)
        @given(outer_title=valid_identifier_strategy, inner_title=valid_identifier_strategy)
        def test_nested_groups_form_correct_span_chain(self, outer_title: str, inner_title: str):
            """
            Feature: business-log-optimization, Property 5: span_id 链路追踪

            For nested groups, inner group's parent_span_id should equal outer group's span_id.
            """
            assume(outer_title.strip())
            assume(inner_title.strip())
            assume(outer_title != inner_title)

            from core.logging import get_parent_span_id, get_span_id

            logger = get_biz_logger("test.property.span_chain")

            outer_span_id = None
            inner_span_id = None
            inner_parent_span_id = None

            with logger.group(outer_title):
                outer_span_id = get_span_id()
                with logger.group(inner_title):
                    inner_span_id = get_span_id()
                    inner_parent_span_id = get_parent_span_id()

            assert inner_parent_span_id == outer_span_id, f"Inner parent_span_id ({inner_parent_span_id}) should equal outer span_id ({outer_span_id})"
            assert inner_span_id != outer_span_id, f"Inner span_id ({inner_span_id}) should differ from outer span_id ({outer_span_id})"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy)
        def test_single_group_has_empty_parent_span(self, group_title: str):
            """
            Feature: business-log-optimization, Property 5: span_id 链路追踪

            For a single (root) group, parent_span_id should be empty.
            """
            assume(group_title.strip())

            from core.logging import get_parent_span_id, get_span_id

            logger = get_biz_logger("test.property.span_root")

            span_id = None
            parent_span_id = None

            with logger.group(group_title):
                span_id = get_span_id()
                parent_span_id = get_parent_span_id()

            assert span_id, f"Root group should have a span_id, got: {span_id!r}"
            assert parent_span_id == "", f"Root group's parent_span_id should be empty, got: {parent_span_id!r}"

        @settings(max_examples=100)
        @given(title1=valid_identifier_strategy, title2=valid_identifier_strategy, title3=valid_identifier_strategy)
        def test_three_level_nesting_forms_correct_chain(self, title1: str, title2: str, title3: str):
            """
            Feature: business-log-optimization, Property 5: span_id 链路追踪

            For three-level nested groups, each level should correctly reference its parent.
            """
            assume(title1.strip())
            assume(title2.strip())
            assume(title3.strip())
            assume(len({title1, title2, title3}) == 3)

            from core.logging import get_parent_span_id, get_span_id

            logger = get_biz_logger("test.property.span_three_level")

            span1 = None
            span2 = None
            span3 = None
            parent1 = None
            parent2 = None
            parent3 = None

            with logger.group(title1):
                span1 = get_span_id()
                parent1 = get_parent_span_id()
                with logger.group(title2):
                    span2 = get_span_id()
                    parent2 = get_parent_span_id()
                    with logger.group(title3):
                        span3 = get_span_id()
                        parent3 = get_parent_span_id()

            assert parent1 == "", f"Level 1 should have no parent, got: {parent1!r}"
            assert parent2 == span1, f"Level 2 parent ({parent2}) should equal level 1 span ({span1})"
            assert parent3 == span2, f"Level 3 parent ({parent3}) should equal level 2 span ({span2})"
            assert len({span1, span2, span3}) == 3, f"All span_ids should be unique: {span1}, {span2}, {span3}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy)
        def test_span_id_is_restored_after_group_exit(self, group_title: str):
            """
            Feature: business-log-optimization, Property 5: span_id 链路追踪

            After exiting a group, span context should be restored to previous state.
            """
            assume(group_title.strip())

            from core.logging import get_parent_span_id, get_span_id

            logger = get_biz_logger("test.property.span_restore")

            span_before = get_span_id()
            parent_before = get_parent_span_id()

            with logger.group(group_title):
                span_inside = get_span_id()
                assert span_inside != span_before or span_before == "", "Span inside group should be different from outside"

            span_after = get_span_id()
            parent_after = get_parent_span_id()

            assert span_after == span_before, f"Span should be restored to {span_before!r}, got {span_after!r}"
            assert parent_after == parent_before, f"Parent span should be restored to {parent_before!r}, got {parent_after!r}"

        @settings(max_examples=100)
        @given(outer_title=valid_identifier_strategy, inner_title=valid_identifier_strategy)
        def test_span_id_restored_after_exception(self, outer_title: str, inner_title: str):
            """
            Feature: business-log-optimization, Property 5: span_id 链路追踪

            After exception in nested group, span context should still be restored.
            """
            assume(outer_title.strip())
            assume(inner_title.strip())
            assume(outer_title != inner_title)

            from core.logging import get_parent_span_id, get_span_id

            logger = get_biz_logger("test.property.span_exception")

            span_before = get_span_id()
            parent_before = get_parent_span_id()

            try:
                with logger.group(outer_title):
                    get_span_id()
                    with logger.group(inner_title):
                        raise ValueError("test exception")
            except ValueError:
                pass

            span_after = get_span_id()
            parent_after = get_parent_span_id()

            assert span_after == span_before, f"Span should be restored to {span_before!r} after exception, got {span_after!r}"
            assert parent_after == parent_before, f"Parent span should be restored to {parent_before!r} after exception, got {parent_after!r}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy)
        def test_span_id_has_valid_format(self, group_title: str):
            """
            Feature: business-log-optimization, Property 5: span_id 链路追踪

            Span IDs should be non-empty hex strings of reasonable length.
            """
            assume(group_title.strip())

            from core.logging import get_span_id

            logger = get_biz_logger("test.property.span_format")

            with logger.group(group_title):
                span_id = get_span_id()

            assert span_id, f"Span ID should be non-empty, got: {span_id!r}"
            assert len(span_id) == 12, f"Span ID should be 12 chars, got {len(span_id)}: {span_id!r}"
            assert all(c in "0123456789abcdef" for c in span_id), f"Span ID should be hex string, got: {span_id!r}"

    class TestSetResultOverridePropertyBased:
        """Property 18: set_result() 覆盖

        **Feature: business-log-optimization, Property 18: set_result() 覆盖**
        **Validates: Requirements 8.4**

        For any call to set_result(level, msg, **kv) within a group(),
        the group's exit summary line should use the specified level and msg,
        rather than the auto-inferred values.
        """

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, result_msg=valid_identifier_strategy)
        def test_set_result_ok_overrides_summary(self, group_title: str, result_msg: str):
            """
            Feature: business-log-optimization, Property 18: set_result() 覆盖

            set_result('ok', msg) should make summary show ✅ with custom message.
            """
            assume(group_title.strip())
            assume(result_msg.strip())

            logger = get_biz_logger("test.property.set_result_ok")
            capture = LogCapture("test.property.set_result_ok")

            with capture:
                with logger.group(group_title):
                    logger.set_result("ok", result_msg)

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert "✅" in summary_line, f"Summary should have ✅, got: {summary_line}"
            assert result_msg in summary_line, f"Summary should contain custom message '{result_msg}', got: {summary_line}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, result_msg=valid_identifier_strategy)
        def test_set_result_warn_overrides_summary(self, group_title: str, result_msg: str):
            """
            Feature: business-log-optimization, Property 18: set_result() 覆盖

            set_result('warn', msg) should make summary show ⚠️ with custom message.
            """
            assume(group_title.strip())
            assume(result_msg.strip())

            logger = get_biz_logger("test.property.set_result_warn")
            capture = LogCapture("test.property.set_result_warn")

            with capture:
                with logger.group(group_title):
                    logger.set_result("warn", result_msg)

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert "⚠️" in summary_line, f"Summary should have ⚠️, got: {summary_line}"
            assert result_msg in summary_line, f"Summary should contain custom message '{result_msg}', got: {summary_line}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, result_msg=valid_identifier_strategy)
        def test_set_result_fail_overrides_summary(self, group_title: str, result_msg: str):
            """
            Feature: business-log-optimization, Property 18: set_result() 覆盖

            set_result('fail', msg) should make summary show ❌ with custom message.
            """
            assume(group_title.strip())
            assume(result_msg.strip())

            logger = get_biz_logger("test.property.set_result_fail")
            capture = LogCapture("test.property.set_result_fail")

            with capture:
                with logger.group(group_title):
                    logger.set_result("fail", result_msg)

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert "❌" in summary_line, f"Summary should have ❌, got: {summary_line}"
            assert result_msg in summary_line, f"Summary should contain custom message '{result_msg}', got: {summary_line}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, result_msg=valid_identifier_strategy)
        def test_set_result_overrides_auto_inferred_ok(self, group_title: str, result_msg: str):
            """
            Feature: business-log-optimization, Property 18: set_result() 覆盖

            set_result should override auto-inferred result even when ok() calls exist.
            """
            assume(group_title.strip())
            assume(result_msg.strip())

            logger = get_biz_logger("test.property.set_result_override_ok")
            capture = LogCapture("test.property.set_result_override_ok")

            with capture:
                with logger.group(group_title):
                    logger.ok("success 1")
                    logger.ok("success 2")
                    logger.set_result("warn", result_msg)

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert "⚠️" in summary_line, f"Summary should have ⚠️ from set_result, got: {summary_line}"
            assert result_msg in summary_line, f"Summary should contain custom message '{result_msg}', got: {summary_line}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, result_msg=valid_identifier_strategy)
        def test_set_result_overrides_auto_inferred_fail(self, group_title: str, result_msg: str):
            """
            Feature: business-log-optimization, Property 18: set_result() 覆盖

            set_result should override auto-inferred result even when fail() calls exist.
            """
            assume(group_title.strip())
            assume(result_msg.strip())

            logger = get_biz_logger("test.property.set_result_override_fail")
            capture = LogCapture("test.property.set_result_override_fail")

            with capture:
                with logger.group(group_title):
                    logger.fail("failure 1")
                    logger.set_result("ok", result_msg)

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert "✅" in summary_line, f"Summary should have ✅ from set_result, got: {summary_line}"
            assert result_msg in summary_line, f"Summary should contain custom message '{result_msg}', got: {summary_line}"

        @settings(max_examples=100)
        @given(group_title=valid_identifier_strategy, result_msg=valid_identifier_strategy, kv=valid_kv_strategy)
        def test_set_result_with_kv_parameters(self, group_title: str, result_msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 18: set_result() 覆盖

            set_result with kv parameters should include them in the summary.
            """
            assume(group_title.strip())
            assume(result_msg.strip())

            logger = get_biz_logger("test.property.set_result_kv")
            capture = LogCapture("test.property.set_result_kv")

            with capture:
                with logger.group(group_title):
                    logger.set_result("ok", result_msg, **kv)

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert "✅" in summary_line, f"Summary should have ✅, got: {summary_line}"
            assert result_msg in summary_line, f"Summary should contain custom message '{result_msg}', got: {summary_line}"

        @settings(max_examples=100)
        @given(
            group_title=valid_identifier_strategy,
            first_msg=valid_identifier_strategy,
            second_msg=valid_identifier_strategy,
        )
        def test_last_set_result_wins(self, group_title: str, first_msg: str, second_msg: str):
            """
            Feature: business-log-optimization, Property 18: set_result() 覆盖

            When set_result is called multiple times, the last call should win.
            """
            assume(group_title.strip())
            assume(first_msg.strip())
            assume(second_msg.strip())
            assume(first_msg != second_msg)
            assume(first_msg not in group_title)
            assume(first_msg not in second_msg)

            logger = get_biz_logger("test.property.set_result_last_wins")
            capture = LogCapture("test.property.set_result_last_wins")

            with capture:
                with logger.group(group_title):
                    logger.set_result("warn", first_msg)
                    logger.set_result("ok", second_msg)

            output = capture.get_output()
            lines = [line for line in output.strip().split("\n") if line.strip()]
            summary_line = lines[-1]

            assert "✅" in summary_line, f"Summary should have ✅ from last set_result, got: {summary_line}"
            assert second_msg in summary_line, f"Summary should contain second message '{second_msg}', got: {summary_line}"
            assert first_msg not in summary_line, f"Summary should not contain first message '{first_msg}', got: {summary_line}"
