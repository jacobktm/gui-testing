#!/usr/bin/env python3
"""Report `from <local package> import <name>` where that name is not bound.

    python3 scripts/check_imports.py [path ...]

A missing re-export is invisible to `py_compile` and to an AST pass over the
importing file: `from harness.reboot import load_completed_messages` parses and
compiles, and the name counts as defined, because the binding lives in another
file.  It fails at *run time*, in the import of `conftest.py`, which is the worst
possible moment - after a machine has been armed for a reboot-aware run and
before a single test has produced evidence.  That is what happened on 2026-12-11
when `load_completed_messages` was added to `harness/reboot/resume.py` and never
added to `harness/reboot/__init__.py`: the test box reported

    ImportError: cannot import name 'load_completed_messages' from 'harness.reboot'

and the run ended before collecting a test.

This checker resolves each import against the repository's own modules and lists
the names the target does not bind.  It only parses: it never imports or executes
anything from the tree, so it is safe to run anywhere.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_PACKAGES = {"__future__"}


def module_path(dotted: str, *, package_of: Path | None) -> Path | None:
    """Resolve a (possibly relative) dotted import to a file in this repo."""
    parts = dotted.split(".")
    if parts[0] == "":  # relative: `from .x import y`
        if package_of is None:
            return None
        base = package_of
        for part in parts[1:]:
            if part == "..":
                base = base.parent
            else:
                base = base / part
    else:
        base = ROOT
        for part in parts:
            base = base / part
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def bound_names(path: Path) -> set[str]:
    """Names bound at module level, including re-exports and `__all__` entries.

    For a package, its submodules and subpackages count too: `from . import
    helper` binds `helper` even though `__init__.py` never mentions it.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    if path.name == "__init__.py":
        package = path.parent
        for child in package.iterdir():
            if child.name.startswith("__") or child.name == "":
                continue
            if child.is_dir():
                if (child / "__init__.py").is_file():
                    names.add(child.name)
            elif child.suffix == ".py":
                names.add(child.stem)
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    continue
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    for element in target.elts:
                        if isinstance(element, ast.Name):
                            names.add(element.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Try,)):
            # Imports in a try block (optional dependencies) still bind names.
            for child in ast.walk(node):
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    for alias in child.names:
                        if alias.name != "*":
                            names.add(alias.asname or alias.name.split(".")[0])
    return names


def check_file(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError) as exc:
        return [f"{path}: could not parse: {exc}"]
    problems: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not node.module and not node.level:
            continue
        if node.module and node.module.split(".")[0] in SKIP_PACKAGES:
            continue
        target = module_path(("." * node.level) + (node.module or ""), package_of=path.parent)
        if target is None:
            continue  # third-party or stdlib
        available = bound_names(target)
        for alias in node.names:
            if alias.name == "*":
                continue
            if alias.name not in available:
                rel = target.relative_to(ROOT) if target.is_relative_to(ROOT) else target
                problems.append(
                    f"{path.relative_to(ROOT)}:{node.lineno}: "
                    f"'{alias.name}' is not bound in {rel}"
                )
    return problems


def main(argv: list[str]) -> int:
    targets = [Path(a) for a in argv[1:]] or [ROOT]
    files: list[Path] = []
    for target in targets:
        if target.is_dir():
            files.extend(
                p
                for p in sorted(target.rglob("*.py"))
                if ".venv" not in p.parts and "__pycache__" not in p.parts
            )
        elif target.suffix == ".py":
            files.append(target)
    problems: list[str] = []
    for path in files:
        problems.extend(check_file(path))
    if problems:
        print("\n".join(problems))
        print(f"\n{len(problems)} import problem(s) across {len(files)} file(s)")
        return 1
    print(f"OK: every local import binds ({len(files)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
