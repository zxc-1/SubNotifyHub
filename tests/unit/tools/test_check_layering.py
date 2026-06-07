from __future__ import annotations

from pathlib import Path

import tools.check_layering as check_layering


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_import_rule_helpers_resolve_layer_rules() -> None:
    assert check_layering._import_root_from_line("from tg_bot.foo import bar") == "tg_bot"
    assert check_layering._import_root_from_line("import integrations.tmdb_gateway") == "integrations"
    assert check_layering._import_root_from_line("print('no import')") is None

    assert check_layering._layer_import_rule("core", "core/services/demo.py", "tg_bot") == "core_services_must_not_import_feature_layers"
    assert check_layering._layer_import_rule("core", "core/bootstrap_app.py", "tg_bot") is None
    assert check_layering._layer_import_rule("integrations", "integrations/demo.py", "admin") == "integrations_must_not_import_interface"


def test_check_layering_without_baseline_reports_violation(tmp_path, monkeypatch, capsys) -> None:
    _write(tmp_path / "core" / "services" / "demo.py", "from tg_bot.foo import bar\n")
    monkeypatch.setattr(check_layering, "ROOT", tmp_path)

    rc = check_layering.main([])

    out = capsys.readouterr().out
    assert rc == 2
    assert "check_layering: FAIL" in out
    assert "core/services/demo.py:1: core_services_must_not_import_feature_layers" in out
    assert "Total violations: 1" in out


def test_check_layering_with_matching_baseline_ignores_existing_violation(tmp_path, monkeypatch, capsys) -> None:
    target = tmp_path / "core" / "services" / "demo.py"
    _write(target, "from tg_bot.foo import bar\n")
    monkeypatch.setattr(check_layering, "ROOT", tmp_path)

    violations = check_layering._check_file(target)
    assert len(violations) == 1
    baseline_line = check_layering._format_violation(violations[0])
    baseline_path = tmp_path / "baseline.txt"
    _write(baseline_path, baseline_line + "\n")

    rc = check_layering.main(["--baseline", str(baseline_path)])

    out = capsys.readouterr().out
    assert rc == 0
    assert "check_layering: OK (baseline matched)" in out
    assert "Ignored existing violations: 1" in out


def test_check_layering_with_baseline_fails_on_new_violations(tmp_path, monkeypatch, capsys) -> None:
    target = tmp_path / "core" / "services" / "demo.py"
    _write(target, "from tg_bot.foo import bar\nfrom admin.routes import router\n")
    monkeypatch.setattr(check_layering, "ROOT", tmp_path)

    first_only = "core/services/demo.py:1: core_services_must_not_import_feature_layers: from tg_bot.foo import bar"
    baseline_path = tmp_path / "baseline.txt"
    _write(baseline_path, first_only + "\n")

    rc = check_layering.main(["--baseline", str(baseline_path)])

    out = capsys.readouterr().out
    assert rc == 2
    assert "check_layering: FAIL (new violations)" in out
    assert "New violations: 1" in out
    assert "Ignored existing violations: 1" in out
    assert "from admin.routes import router" in out
