# pr154-legacy-frontend-cleanup TDD Evidence

- Behavior: 旧 SSR 前端静态资源、原型页和旧登录/改密模板已从 SPA 交付路径中移除，同时保留 `static/img` 与 `templates/index.html.j2`。
- RED test: `tests/unit/test_legacy_frontend_artifacts_removed.py::test_legacy_ssr_frontend_artifacts_are_removed`
- RED command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_legacy_frontend_artifacts_removed.py`
- RED failure: `AssertionError`，`existing` 包含 `static/css`、`static/js`、`static/prototype/dashboard-unique.html`、`static/vendor/chart.umd.min.js`、`templates/login.html`、`templates/password.html`。
- Implementation files: `services/dedup/api/schedule.py`, `static/css/*`, `static/js/*`, `static/prototype/dashboard-unique.html`, `static/vendor/chart.umd.min.js`, `templates/login.html`, `templates/password.html`, `tests/contract/test_dashboard_home_layout_contract.py`, `tests/unit/test_admin_login_template_contract.py`, `tests/unit/test_static_assets_source_mode.py`, `tests/unit/test_legacy_frontend_artifacts_removed.py`
- GREEN command: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_legacy_frontend_artifacts_removed.py`
- Broader verification: `PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dashboard_home_layout_contract.py tests/unit/test_static_assets_source_mode.py tests/unit/test_legacy_frontend_artifacts_removed.py`; `cd frontend && pnpm build`; `npm run clean`
