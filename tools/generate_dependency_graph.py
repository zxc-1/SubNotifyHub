#!/usr/bin/env python3
"""Generate dependency graph for core submodules.

This tool analyzes import relationships between core submodules and generates
a Mermaid diagram showing the dependency structure.

Usage:
    python tools/generate_dependency_graph.py [--output FILE] [--format FORMAT]

Options:
    --output FILE    Output file path (default: docs/dependency_graph.md)
    --format FORMAT  Output format: mermaid, dot (default: mermaid)

Requirements: 9.1
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set, Tuple


# Core submodules to analyze
CORE_SUBMODULES = [
    "core.logging",
    "core.http",
    "core.cache",
    "core.storage",
    "core.plugins",
    "core.exceptions",
]

# External modules to track (for context)
EXTERNAL_MODULES = [
    "settings",
    "ports",
    "domain",
    "application",
    "notifier",
    "tg_bot",
    "forward_bridge",
    "integrations",
    "admin",
    "api",
]


def get_module_files(module_path: Path) -> List[Path]:
    """Get all Python files in a module directory."""
    if not module_path.exists():
        return []
    return list(module_path.glob("**/*.py"))


def extract_imports(file_path: Path) -> Set[str]:
    """Extract all import statements from a Python file."""
    imports = set()
    try:
        content = file_path.read_text(encoding="utf-8")
        tree = ast.parse(content)
    except (SyntaxError, UnicodeDecodeError):
        return imports

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
                if "." in alias.name:
                    imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split(".")[0])
                imports.add(node.module)
    return imports


def analyze_submodule_dependencies(
    root_dir: Path,
) -> Dict[str, Set[str]]:
    """Analyze dependencies between core submodules."""
    dependencies: Dict[str, Set[str]] = defaultdict(set)

    for submodule in CORE_SUBMODULES:
        module_path = root_dir / submodule.replace(".", "/")
        files = get_module_files(module_path)

        for file_path in files:
            imports = extract_imports(file_path)
            for imp in imports:
                # Check if import is another core submodule
                for other_submodule in CORE_SUBMODULES:
                    if imp == other_submodule or imp.startswith(other_submodule + "."):
                        if other_submodule != submodule:
                            dependencies[submodule].add(other_submodule)

    return dependencies


def analyze_external_dependencies(
    root_dir: Path,
) -> Dict[str, Set[str]]:
    """Analyze which external modules depend on core submodules."""
    dependencies: Dict[str, Set[str]] = defaultdict(set)

    for ext_module in EXTERNAL_MODULES:
        module_path = root_dir / ext_module
        files = get_module_files(module_path)

        for file_path in files:
            imports = extract_imports(file_path)
            for imp in imports:
                for submodule in CORE_SUBMODULES:
                    if imp == submodule or imp.startswith(submodule + "."):
                        dependencies[ext_module].add(submodule)

    return dependencies


def detect_circular_dependencies(
    dependencies: Dict[str, Set[str]]
) -> List[Tuple[str, str]]:
    """Detect circular dependencies between modules."""
    circular = []
    for module, deps in dependencies.items():
        for dep in deps:
            if module in dependencies.get(dep, set()):
                pair = tuple(sorted([module, dep]))
                if pair not in circular:
                    circular.append(pair)
    return circular


def generate_mermaid(
    internal_deps: Dict[str, Set[str]],
    external_deps: Dict[str, Set[str]],
    circular: List[Tuple[str, str]],
) -> str:
    """Generate Mermaid diagram."""
    lines = ["```mermaid", "graph TD"]

    # Subgraph for core submodules
    lines.append("    subgraph core[Core Submodules]")
    for submodule in CORE_SUBMODULES:
        short_name = submodule.replace("core.", "")
        lines.append(f"        {short_name}[{short_name}]")
    lines.append("    end")

    # Internal dependencies
    lines.append("")
    lines.append("    %% Internal dependencies")
    for module, deps in sorted(internal_deps.items()):
        src = module.replace("core.", "")
        for dep in sorted(deps):
            dst = dep.replace("core.", "")
            # Mark circular dependencies
            if (module, dep) in circular or (dep, module) in circular:
                lines.append(f"    {src} -.->|circular| {dst}")
            else:
                lines.append(f"    {src} --> {dst}")

    # External dependencies (simplified)
    if external_deps:
        lines.append("")
        lines.append("    %% External module usage")
        lines.append("    subgraph external[External Modules]")
        for ext in sorted(external_deps.keys()):
            if external_deps[ext]:
                lines.append(f"        {ext}[{ext}]")
        lines.append("    end")

        for ext, deps in sorted(external_deps.items()):
            for dep in sorted(deps):
                dst = dep.replace("core.", "")
                lines.append(f"    {ext} -.-> {dst}")

    lines.append("```")
    return "\n".join(lines)


def generate_dot(
    internal_deps: Dict[str, Set[str]],
    external_deps: Dict[str, Set[str]],
    circular: List[Tuple[str, str]],
) -> str:
    """Generate DOT format graph."""
    lines = [
        "digraph dependencies {",
        "    rankdir=TB;",
        "    node [shape=box];",
        "",
        "    // Core submodules",
        "    subgraph cluster_core {",
        '        label="Core Submodules";',
    ]

    for submodule in CORE_SUBMODULES:
        short_name = submodule.replace("core.", "")
        lines.append(f'        {short_name} [label="{short_name}"];')

    lines.append("    }")
    lines.append("")
    lines.append("    // Dependencies")

    for module, deps in sorted(internal_deps.items()):
        src = module.replace("core.", "")
        for dep in sorted(deps):
            dst = dep.replace("core.", "")
            if (module, dep) in circular or (dep, module) in circular:
                lines.append(f'    {src} -> {dst} [style=dashed, color=red];')
            else:
                lines.append(f"    {src} -> {dst};")

    lines.append("}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Generate dependency graph for core submodules"
    )
    parser.add_argument(
        "--output",
        "-o",
        default="docs/dependency_graph.md",
        help="Output file path",
    )
    parser.add_argument(
        "--format",
        "-f",
        choices=["mermaid", "dot"],
        default="mermaid",
        help="Output format",
    )
    parser.add_argument(
        "--include-external",
        action="store_true",
        help="Include external module dependencies",
    )
    args = parser.parse_args()

    # Find project root
    root_dir = Path(__file__).parent.parent

    print("Analyzing core submodule dependencies...")
    internal_deps = analyze_submodule_dependencies(root_dir)

    external_deps: Dict[str, Set[str]] = {}
    if args.include_external:
        print("Analyzing external module dependencies...")
        external_deps = analyze_external_dependencies(root_dir)

    print("Detecting circular dependencies...")
    circular = detect_circular_dependencies(internal_deps)

    if circular:
        print(f"WARNING: Found {len(circular)} circular dependency pair(s):")
        for a, b in circular:
            print(f"  - {a} <-> {b}")
    else:
        print("No circular dependencies found.")

    # Generate output
    if args.format == "mermaid":
        output = generate_mermaid(internal_deps, external_deps, circular)
    else:
        output = generate_dot(internal_deps, external_deps, circular)

    # Write output
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if args.format == "mermaid" and output_path.suffix == ".md":
        # Wrap in markdown
        content = f"# Core Module Dependency Graph\n\n{output}\n"
    else:
        content = output

    output_path.write_text(content, encoding="utf-8")
    print(f"Dependency graph written to: {output_path}")

    # Print summary
    print("\nDependency Summary:")
    for module in CORE_SUBMODULES:
        deps = internal_deps.get(module, set())
        short_name = module.replace("core.", "")
        if deps:
            dep_names = ", ".join(d.replace("core.", "") for d in sorted(deps))
            print(f"  {short_name} -> {dep_names}")
        else:
            print(f"  {short_name} (no internal dependencies)")

    return 0 if not circular else 1


if __name__ == "__main__":
    sys.exit(main())
