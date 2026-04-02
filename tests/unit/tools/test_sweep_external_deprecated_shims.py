from __future__ import annotations

from pathlib import Path

from tools.sweep_external_deprecated_shims import (
    collect_workspace_surface,
    filter_surface_by_modules,
    render_human_report,
    render_tracker_markdown,
)


def test_collect_workspace_surface_detects_python_imports_and_text_refs(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    python_file = workspace / "jobs" / "legacy_sync.py"
    python_file.parent.mkdir(parents=True)
    python_file.write_text(
        "\n".join(
            [
                "import importlib",
                "from core.env_store import update_env_file",
                "module = importlib.import_module('notifier.config')",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    js_file = workspace / "scripts" / "notes.js"
    js_file.parent.mkdir(parents=True, exist_ok=True)
    js_file.write_text('const legacy = "settings._legacy_all";\n', encoding="utf-8")

    surface = collect_workspace_surface([workspace], exclude_paths=[])

    assert surface["scanned_files"] == 2
    assert [(item.module, item.mechanism) for item in surface["actual_imports"]] == [
        ("core.env_store", "from_import"),
        ("notifier.config", "importlib.import_module"),
    ]
    assert [(item.module, item.mechanism) for item in surface["text_references"]] == [
        ("settings._legacy_all", "text_reference"),
    ]
    assert surface["summary"]["actual_imports"]["core.env_store"] == 1
    assert surface["summary"]["text_references"]["settings._legacy_all"] == 1


def test_collect_workspace_surface_respects_excluded_paths(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    keep_file = workspace / "keep" / "consumer.py"
    keep_file.parent.mkdir(parents=True)
    keep_file.write_text("from notifier.models import NotificationContent\n", encoding="utf-8")

    excluded_dir = workspace / "private"
    excluded_file = excluded_dir / "legacy.py"
    excluded_dir.mkdir(parents=True)
    excluded_file.write_text("from core.logging_setup import init_logging\n", encoding="utf-8")

    surface = collect_workspace_surface([workspace], exclude_paths=[excluded_dir])

    assert [(item.module, item.path) for item in surface["actual_imports"]] == [
        ("notifier.models", keep_file.as_posix()),
    ]


def test_render_human_report_mentions_zero_hit_baseline(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    file_path = workspace / "app.py"
    file_path.parent.mkdir(parents=True)
    file_path.write_text("print('hello')\n", encoding="utf-8")

    surface = collect_workspace_surface([workspace], exclude_paths=[])
    report = render_human_report(surface)

    assert "已扫描文件: 1" in report
    assert "真实导入命中: 0" in report
    assert "纯文本提及: 0" in report
    assert "未发现 deprecated shim 命中" in report


def test_render_tracker_markdown_emits_tracker_ready_tables(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    file_path = workspace / "notes.py"
    file_path.parent.mkdir(parents=True)
    file_path.write_text("print('hello')\n", encoding="utf-8")

    surface = collect_workspace_surface([workspace], exclude_paths=[])
    report = render_tracker_markdown(surface, as_of="2026-03-31")

    assert "## 4.3 首轮盘点记录模板（脚本输出）" in report
    assert "`Settings owner`" in report
    assert "统一脚本复核未发现命中" in report
    assert "--as-of 2026-03-31 --tracker-markdown" in report
    assert "## 5.1 首周 review 记录模板（脚本输出）" in report
    assert "deploy / cron / 私仓范围仍未确认" in report


def test_render_tracker_markdown_mentions_first_hit_sample(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    file_path = workspace / "jobs" / "legacy_sync.py"
    file_path.parent.mkdir(parents=True)
    file_path.write_text("from core.logging_setup import init_logging\n", encoding="utf-8")

    surface = collect_workspace_surface([workspace], exclude_paths=[])
    report = render_tracker_markdown(surface, as_of="2026-03-31")

    assert "发现 1 处命中" in report
    assert "core.logging_setup" in report
    assert "补 owner 认领、确认 caller 来源与迁移日期" in report


def test_filter_surface_by_modules_keeps_only_selected_owner_group(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    file_path = workspace / "jobs" / "legacy_sync.py"
    file_path.parent.mkdir(parents=True)
    file_path.write_text(
        "\n".join(
            [
                "from core.logging_setup import init_logging",
                "from notifier.models import NotificationContent",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    surface = collect_workspace_surface([workspace], exclude_paths=[])
    core_surface = filter_surface_by_modules(surface, ("core.logging_setup", "core.bizlogger_adapter", "core.env_store"))

    assert [(item.module, item.mechanism) for item in core_surface["actual_imports"]] == [
        ("core.logging_setup", "from_import"),
    ]
    assert core_surface["summary"]["actual_imports"]["core.logging_setup"] == 1
    assert core_surface["summary"]["actual_imports"]["notifier.models"] == 0


def test_render_tracker_markdown_can_limit_to_single_owner_group(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    file_path = workspace / "jobs" / "legacy_sync.py"
    file_path.parent.mkdir(parents=True)
    file_path.write_text("from core.logging_setup import init_logging\n", encoding="utf-8")

    surface = collect_workspace_surface([workspace], exclude_paths=[])
    core_surface = filter_surface_by_modules(surface, ("core.logging_setup", "core.bizlogger_adapter", "core.env_store"))
    report = render_tracker_markdown(
        core_surface,
        as_of="2026-03-31",
        owner_groups=(
            {
                "slug": "core",
                "owner": "Core owner",
                "modules": ("core.logging_setup", "core.bizlogger_adapter", "core.env_store"),
                "scope": "本机工作区 + 运维脚本 / 初始化脚本 / 下游集成仓",
                "follow_up": "继续确认 deploy / 集成仓 / 私有脚本目录",
            },
        ),
    )

    assert "`Core owner`" in report
    assert "`Settings owner`" not in report
    assert "core.logging_setup" in report
    assert "--owner-group core --as-of 2026-03-31 --tracker-markdown" in report
