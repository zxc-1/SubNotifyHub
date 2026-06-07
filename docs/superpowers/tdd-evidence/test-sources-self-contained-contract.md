# test-sources-self-contained-contract TDD Evidence

- Behavior: 测试必须自包含写具体行为契约，不允许引用或读取仓库文档、设计稿、方案文档作为测试契约来源。
- RED test: `tests/contract/test_test_sources_self_contained_contract.py::test_tests_are_self_contained_behavior_contracts_not_document_contracts`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_test_sources_self_contained_contract.py::test_tests_are_self_contained_behavior_contracts_not_document_contracts`
- RED failure: 新守门测试列出既有 `docs/...`、`design.md`、方案文档引用，证明测试仍把文档当契约来源。
- Implementation files: `tests/contract/test_test_sources_self_contained_contract.py`, `tools/guardrail_manifest.py`, `tests/conftest.py`, `tests/contract/*`, `tests/unit/tools/*`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_test_sources_self_contained_contract.py::test_tests_are_self_contained_behavior_contracts_not_document_contracts`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract`; `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache <affected files>`; `npm run clean`
