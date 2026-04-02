import ast
from pathlib import Path

BASELINE_PATH = Path("tools/baselines/broad_exception_paths.txt")

SCAN_ROOTS = (
    Path("services"),
    Path("application/usecases"),
    Path("web_access/executors"),
)


def _owner_name(parents: dict[ast.AST, ast.AST], node: ast.AST) -> str:
    current = node
    while current in parents:
        current = parents[current]
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current.name
    return "<module>"


def _scan_broad_exception_blocks() -> list[str]:
    offenders: list[str] = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            parents: dict[ast.AST, ast.AST] = {}
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[child] = parent
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and node.type is not None and getattr(node.type, "id", "") == "Exception":
                    offenders.append(f"{path.as_posix()}::{_owner_name(parents, node)}")
    return sorted(set(offenders))


def _load_baseline() -> list[str]:
    if not BASELINE_PATH.exists():
        return []
    return [line.strip() for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_broad_exception_scan_matches_committed_baseline() -> None:
    assert _scan_broad_exception_blocks() == _load_baseline()
