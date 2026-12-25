#!/usr/bin/env python3
"""Report global names a file reads that it never binds.

`python -m py_compile` - what this repository checked itself with until now - only proves the text parses.
Two real defects passed it on 2026-12-24 and both surfaced as a `NameError` on a lab box, after minutes of
GUI work had been spent reaching the line:

    tests/cosmic-settings/test_time_format.py   called run_witness(...) on the failure path of a test that
                                                passes, and never imported it
    workflows/cosmic_settings/settings.py       called wheel(...) from the scroll verb added that day, and
                                                never imported it

The first is the reason this exists: **a failure path of a green test is code that runs once a year, on the
day it matters most**, and nothing exercised it.

`symtable` is used rather than a hand-rolled `ast` walk because it already knows what a checker gets wrong -
parameters, comprehension scopes, `with`/`for`/`except` targets, `global`/`nonlocal`, and the difference
between a closure's free variable and a module-level name that was never bound.  It is not a linter: it
answers one question, with no third-party dependency, because it runs on a lab box whose venv has none.
"""
from __future__ import annotations

import argparse
import builtins
import symtable
import sys
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "__pycache__", "artifacts", "node_modules"}
DUNDER = {"__name__", "__file__", "__doc__", "__spec__", "__loader__", "__package__", "__builtins__",
          "__debug__", "__annotations__",
          # Implicit on Python 3.14 (the 26.04 box's interpreter), loaded by every module with deferred
          # annotations and bound by no file - the setup preflight there printed it against eleven files as
          # "read as a global but never bound".  A name the interpreter provides is not a NameError waiting
          # to happen, which is the only thing this checker reports.
          "__conditional_annotations__"}


def _module_bindings(table: symtable.SymbolTable) -> set[str]:
    """Names the module itself provides: imports, assignments, and the functions and classes it defines."""
    names = {symbol.get_name() for symbol in table.get_symbols()
             if symbol.is_assigned() or symbol.is_imported()}
    for child in table.get_children():
        if child.get_name() not in ("<lambda>", "<listcomp>", "<dictcomp>", "<setcomp>", "<genexpr>"):
            names.add(child.get_name())
    return names


def _referenced_globals(table: symtable.SymbolTable, lines: dict[str, int]) -> None:
    """Every name referenced through the module scope, at any depth.

    A closure's free variable is `is_free()`, not `is_global()`, so this does not mistake a nested function
    reading its enclosing function's variable for a missing import.
    """
    for symbol in table.get_symbols():
        if symbol.is_referenced() and symbol.is_global():
            lines.setdefault(symbol.get_name(), getattr(symbol, "get_lineno", lambda: 0)())
    for child in table.get_children():
        _referenced_globals(child, lines)


def check_file(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    try:
        top = symtable.symtable(source, str(path), "exec")
    except SyntaxError:
        return []            # py_compile reports that; it is not this script's question
    referenced: dict[str, int] = {}
    _referenced_globals(top, referenced)
    bound = _module_bindings(top) | set(dir(builtins)) | DUNDER
    missing = sorted(name for name in referenced if name not in bound)
    return [f"{path}:{referenced[name]}: {name} is read as a global but never bound in this file"
            for name in missing]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Report global names a file reads but never binds.")
    parser.add_argument("roots", nargs="*", default=["."], help="files or directories to check")
    parser.add_argument("-q", "--quiet", action="store_true", help="print findings only")
    args = parser.parse_args(argv)

    files: list[Path] = []
    for root in args.roots:
        base = Path(root)
        if base.is_file():
            files.append(base)
        elif base.is_dir():
            files.extend(p for p in sorted(base.rglob("*.py"))
                         if not (set(p.parts) & SKIP_DIRS))

    problems: list[str] = []
    for path in files:
        try:
            problems.extend(check_file(path))
        except (OSError, UnicodeDecodeError) as error:
            problems.append(f"{path}: unreadable: {error}")

    for line in problems:
        print(line)
    if not args.quiet:
        print(f"names: {len(files)} file(s), {len(problems)} unresolved global name(s)")
    # Findings are printed and not fatal.  A name can legitimately appear at runtime - a module that
    # installs one into itself, a `conftest` that injects one - and a preflight must never be able to stop
    # a measurement run on a false positive.
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
