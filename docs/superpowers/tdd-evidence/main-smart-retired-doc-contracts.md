# main-smart-retired-doc-contracts TDD Evidence

- Behavior: Main Smart Suite 的 `tests/contract` 目标在治理 docs 真相源已退役且不再追踪时，应跳过依赖这些 docs/历史 manifest 状态的契约测试，不再因缺失 docs 文件或退役 bundle 断言失败。
- RED test: `tests/contract/test_guardrail_truth_source_rollout_contract.py::test_guardrail_manifest_lists_contract_guardrail_bundle` and `tests/contract/test_hotspot_guardrails_phase2_contract.py::test_ci_contract_step_mentions_phase2_guardrails`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_guardrail_truth_source_rollout_contract.py::test_guardrail_manifest_lists_contract_guardrail_bundle tests/contract/test_hotspot_guardrails_phase2_contract.py::test_ci_contract_step_mentions_phase2_guardrails`
- RED failure: 两个用例失败：`test_guardrail_manifest_lists_contract_guardrail_bundle` 仍要求 `tools/guardrail_manifest.py` 包含已退役的 `test_governance_guardrails_contract.py`；`test_ci_contract_step_mentions_phase2_guardrails` 仍要求 `CONTRACT_GUARDRAIL_TESTS` 包含已退役的 `test_hotspot_guardrails_phase2_contract.py`。
- Implementation files: `tests/conftest.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_guardrail_truth_source_rollout_contract.py::test_guardrail_manifest_lists_contract_guardrail_bundle tests/contract/test_hotspot_guardrails_phase2_contract.py::test_ci_contract_step_mentions_phase2_guardrails` → `ss [100%]`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract --junitxml=artifacts/junit-main-contract-local.xml`
