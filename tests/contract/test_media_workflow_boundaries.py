import ast
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_import_check_recognizes_package_and_relative_imports(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    source = tmp_path / "services/media_workflows/probe.py"
    source.parent.mkdir(parents=True)
    source.write_text("from services import dedup\nfrom ..dedup import bootstrap\n", encoding="utf-8")
    assert {"services.dedup", "services.dedup.bootstrap"} <= _imports(source)


def test_native_media_dependencies_follow_module_ownership():
    directories = {
        "domain/media_workflows": (
            "sqlalchemy",
            "aiosqlite",
            "sqlite3",
            "fastapi",
            "httpx",
            "p115client",
            "telethon",
            "services",
            "integrations",
            "admin",
            "application",
        ),
        "ports/media_workflows": ("services", "integrations", "admin", "application", "aiosqlite", "sqlite3", "p115client", "telethon"),
        "services/media_workflows": ("tg_bot", "forward_bridge", "rex_bridge", "services.hotlist", "services.mediahelp", "services.dedup"),
        "application/usecases/media_workflows": ("tg_bot", "forward_bridge", "rex_bridge", "services.mediahelp", "services.dedup"),
        "services/dedup": ("services.media_workflows", "integrations.media_workflows", "application.usecases.media_workflows", "domain.media_workflows"),
    }
    for directory, forbidden in directories.items():
        paths = list((ROOT / directory).rglob("*.py"))
        assert paths, directory
        for path in paths:
            assert not (_imports(path) & set(forbidden)), path
    routes = list((ROOT / "admin").glob("routes_media_*.py"))
    assert routes
    for path in routes:
        assert not (_imports(path) & {"sqlite3", "aiosqlite", "p115client", "telethon"}), path


def _imports(path):
    names = set()
    package = ".".join(path.parent.relative_to(ROOT).parts)
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            names.update(f"{module}.{item.name}" for item in node.names)
    return {prefix for name in names for prefix in (".".join(name.split(".")[:i]) for i in range(1, len(name.split(".")) + 1))}
