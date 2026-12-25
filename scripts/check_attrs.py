#!/usr/bin/env python3
"""Report an attribute read off a repo-defined class that the class does not define.

`py_compile` proves the text parses.  `scripts/check_names.py` asks which globals a file reads without binding
them.  Neither sees today's three failures, which were all one shape and all found on a lab box, minutes of GUI
work past the point where they were cheap:

    tests/cosmic-settings/test_time_format.py   settings.artifacts.record_test(...)  - RunArtifacts defines
                                                                                       record_item, not this
    probes/panel_opacity_value.py              artifacts.directory                   - the attribute is run_dir
    probes/sound_rows.py                       word.confidence                      - Word's field is `conf`

Two of the three came from writing a call from memory against a class that lives in this repository.  This
answers that question and no more: when the object's class is defined here and can be worked out from the code
in front of the checker, is the attribute it is asked for defined on it?

How the class is worked out - the three ways these objects are actually made:

* `RunArtifacts.create(...)`, or any `Cls.method(...)`: the object is a `Cls`;
* `words = words_in_region(frame, box)` where that function's return annotation is `list[Word]`: `words` holds
  `Word`s, and `for word in words` binds one;
* `x = SomeRepoClass(...)`.

Four rules that only exist because the first two runs on a lab box produced 19 findings, then 9, and **not one
of them was real**:

* **a name annotated `list[X]` / `dict[str, X]` is a container, not X**: its attributes are the collection's,
  and this checker knows nothing about builtins.  `_flavors.append` was `list[type["PlatformFlavor"]]` read as
  if `_flavors` were a flavor.  Only what a `for` binds *out of* a container is treated as an element;
* **a subclass answers what its repo-defined parents answer**.  `_open_settings_window` was called on
  `ProfileTransitionWorkflow` and defined on `System76PowerGUIWorkflow`; Python resolves that, and a checker
  that reports it is a generator of false positives, which is the one thing that gets a preflight check deleted;
* **every object answers its own dunders**: `f.__name__` over a list of classes is not a finding, because that
  attribute was never the class's to define;
* **one name bound to two classes is no answer at all**.  `crops` is a `list[DisplayCrop]` in one function and a
  `DisplayCrops` in another; the checker is per-module and has no scopes, so the honest response is silence, and
  guessing produced two `crops.append` findings.  The rule has two halves - a name bound to two *classes*, and a
  name that is class-bound **and** a named container - and both must silence it; dropping the second half at the
  call site is how those two findings came back on 2026-12-25, this time printed by the pre-commit hook.

What it deliberately does **not** reach: a receiver that is itself an attribute, like `settings.artifacts` in the
first example above, or a name bound to **what a function returns**.  Resolving those means knowing the declared
type of a class attribute or a return value across modules, which is a different and much larger inference, and
getting it wrong produces findings that look like the real kind.  Two of the three typos that reached lab boxes
would have been caught; the third stays with the reviewer.

The second limitation is not hypothetical: written on 2026-12-25, `tests/cosmic-settings/test_sound_amplification.py`
read `result.report` from `settings.act(...)`, and `WorkflowResult`'s fourth field is called `data` - the same
mistake class as the three it was built for, and this checker cannot see it, because `result` is bound to a call
and not to a class named in the file.  It was caught by reading `harness/workflows/base.py` before deploying, and
the rule it points at is the one worth keeping: when a test asks an object for a field, the dataclass that builds
it gets opened.

Anything it cannot resolve it leaves alone: this is written to be silent rather than clever.  Findings are
printed and **not fatal**, for the reason the name check's are not - a class that answers attributes it does not
define, or an attribute attached in another module, is legal Python, and no preflight may stop a measurement run
on a guess.

Honest status, stated where a reader can hold it to account: as of 2026-12-25 this checker has reported **zero**
true findings on this repository - its output on the full tree is empty.  It exists for the three attribute
typos that reached lab boxes on 2026-12-24 (`artifacts.record_test`, `artifacts.directory`,
`word.confidence`), all three of which are reads off a name bound to a repo class in the same file, which is the
shape it does check.  A guard that has not yet caught anything is insurance, not a result, and it is wired in as
printed output rather than as a gate for exactly that reason.
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "__pycache__", "artifacts", "node_modules"}
#: attributes every object answers, however it is defined
KNOWN_ANYWHERE = {
    "__dict__", "__class__", "__doc__", "__init__", "__module__", "__slots__", "__annotations__",
    "__post_init__", "__weakref__", "__eq__", "__ne__", "__repr__", "__hash__", "__str__", "__len__",
    "__iter__", "__next__", "__enter__", "__exit__", "__contains__", "__getitem__", "__setitem__",
    "__getattr__", "__setattr__", "__delattr__", "__call__", "__format__", "__reduce__", "__reduce_ex__",
    "__getstate__", "__setstate__", "__subclasshook__", "__init_subclass__",
}


def _annotation_class(node: ast.expr | None, classes: set[str]) -> tuple[str, bool] | None:
    """The repo class an annotation points at, and whether the annotation makes it a **container**.

    `list[Word]` names a list *of* Words, and an attribute read off that list belongs to `list` - which this
    checker knows nothing about.  A container binding must therefore never be judged against the element class,
    and that is why the first run of this script reported 19 findings without one true one among them:
    `_flavors.append` was `_flavors: list[type["PlatformFlavor"]]` being read as if `_flavors` were a flavor.
    """
    if node is None:
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _annotation_class(node.left, classes)
    if isinstance(node, ast.Name):
        return (node.id, False) if node.id in classes else None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:                        # a forward reference: `-> "list[Word]"`
            return _annotation_class(ast.parse(node.value, mode="eval").body, classes)
        except SyntaxError:
            return None
    if isinstance(node, ast.Subscript):
        elements = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        for element in reversed(elements):        # a mapping's value type is the interesting half
            found = _annotation_class(element, classes)
            if found:
                return (found[0], True)           # the annotation wraps it: a container, not an element
    return None


def _class_members(tree: ast.Module) -> dict[str, set[str]]:
    """For each repo class: its methods, its annotated fields, anything it assigns to `self`."""
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        members: set[str] = set()
        for statement in node.body:
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                members.add(statement.name)
            elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                members.add(statement.target.id)
            elif isinstance(statement, (ast.Assign, ast.AugAssign)):
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                members |= {target.id for target in targets if isinstance(target, ast.Name)}
        for inner in ast.walk(node):
            # `self.thing = ...` inside a method is a field like any other: Manifest's `items` is declared that
            # way, and a checker that only reads class bodies would report every use of it missing.
            if isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name) \
                    and inner.value.id == "self" and isinstance(inner.ctx, (ast.Store, ast.Del)):
                members.add(inner.attr)
        out[node.name] = members
    return out


def _attributes_assigned_somewhere(trees: list[ast.Module]) -> set[str]:
    """Names assigned as an attribute anywhere.  Not evidence about a class - evidence about when to hush."""
    assigned: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
                assigned.add(node.attr)
    return assigned


def _bindings(module: ast.Module, classes: set[str]) -> tuple[dict[str, dict[str, int]], set[str]]:
    """`(name -> {class: line bound}, names that hold a **container** of a repo class)`.

    Per module and deliberately shallow: one binding, then use.  A name rebound to another type is not tracked,
    and a name whose type cannot be resolved produces no findings at all.  Containers are kept separate because
    their attributes are the collection's (`append`, `sort`) while the elements a `for` pulls out of them are
    what have the fields worth checking - conflating the two is how the first run of this script reported
    nineteen findings and not one real one.
    """
    bound: dict[str, dict[str, int]] = {}
    container_of: dict[str, str] = {}
    returns: dict[str, ast.expr] = {}
    for node in ast.walk(module):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            returns.setdefault(node.name, node.returns)

    def record(name: str, cls: str, line: int) -> None:
        bound.setdefault(name, {}).setdefault(cls, line)

    def resolved(node: ast.expr) -> tuple[str, bool] | None:
        """The repo class behind an expression, and whether the expression is a container of it."""
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id in classes:
                    return (node.func.id, False)                    # Cls(...)
                return _annotation_class(returns.get(node.func.id), classes)     # a function defined here
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id in classes:
                return (node.func.value.id, False)                  # Cls.create(...)
            return None
        if isinstance(node, ast.Name):
            if node.id in container_of:
                return (container_of[node.id], True)
            owners = bound.get(node.id)
            return (next(iter(owners)), False) if owners and len(owners) == 1 else None
        return None

    def object_class(node: ast.expr) -> str | None:
        found = resolved(node)
        return found[0] if found and not found[1] else None

    def element_class(node: ast.expr) -> str | None:
        found = resolved(node)
        return found[0] if found and found[1] else None

    for node in ast.walk(module):
        if isinstance(node, ast.Assign):
            cls = object_class(node.value)
            if cls:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        record(target.id, cls, node.lineno)
            else:
                element = element_class(node.value)
                if element:
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            container_of[target.id] = element
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found = _annotation_class(node.annotation, classes)
            if found and not found[1]:
                record(node.target.id, found[0], node.lineno)
            elif found:
                container_of[node.target.id] = found[0]
        elif isinstance(node, ast.For) and isinstance(node.target, ast.Name):
            cls = element_class(node.iter)
            if cls:
                record(node.target.id, cls, node.lineno)
        elif isinstance(node, ast.comprehension) and isinstance(node.target, ast.Name):
            cls = element_class(node.iter)
            if cls:
                # `ast.comprehension` carries no line number of its own; the target it binds does.
                record(node.target.id, cls, node.target.lineno)
    return bound, set(container_of)


def check_tree(tree: ast.Module, members: dict[str, set[str]], hush: set[str],
               bound: dict[str, dict[str, int]], containers: set[str]) -> list[tuple[int, str]]:
    """`(line, message)` for every attribute read off a typed name whose class does not define it."""
    findings: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or not isinstance(node.value, ast.Name):
            continue
        if not isinstance(node.ctx, ast.Load):
            continue
        owners = bound.get(node.value.id)
        if not owners or node.attr in KNOWN_ANYWHERE or node.attr in hush:
            continue
        if node.attr.startswith("__") and node.attr.endswith("__"):
            # Every object answers its dunders.  `f.__name__` on a `for` over a list of classes was the second
            # run's only new finding, and it is not a finding: the attribute is not the class's to define.
            continue
        if len(owners) > 1:
            # One name, several classes, different places in the module - `crops` is a `list[DisplayCrop]` in
            # one function and a `DisplayCrops` in another.  This checker is per-module and deliberately shallow
            # (no scopes), so a multiply-bound name has no single answer, and guessing one produced two findings
            # about `crops.append` on 2026-12-25 out of a set that was already all false positives.
            continue
        if node.value.id in containers:
            # The other half of that same rule, and the half this function originally forgot: `crops` is bound to
            # **one** repo class (from `crop_displays(...)`, whose return annotation says so) and is also a named
            # container elsewhere in the module (`crops: list[DisplayCrop] = []`).  Two answers, no scope to tell
            # which one this read is inside, so silence - and a container's attributes are the collection's
            # anyway, which the checker knows nothing about.  Dropping this set at the call site is exactly how
            # the two `crops.append` findings came back and were printed by the pre-commit hook on 2026-12-25.
            continue
        for cls, declared_line in owners.items():
            known = members.get(cls)
            if known is None or node.attr in known:
                continue
            visible = sorted(member for member in known if not member.startswith("__"))
            findings.append((node.lineno,
                             f"{node.value.id}.{node.attr} - {cls} defines no {node.attr!r} "
                             f"(that name is bound to a {cls} at line {declared_line}); its members are "
                             f"{', '.join(visible[:16]) or 'nothing'}"))
    return findings


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Report attributes a repo-defined class does not define.")
    parser.add_argument("roots", nargs="*", default=["."], help="files or directories to check")
    parser.add_argument("-q", "--quiet", action="store_true", help="print findings only")
    args = parser.parse_args(argv)

    files: list[Path] = []
    for root in args.roots:
        base = Path(root)
        if base.is_file():
            files.append(base)
        elif base.is_dir():
            files.extend(p for p in sorted(base.rglob("*.py")) if not (set(p.parts) & SKIP_DIRS))

    trees: dict[Path, ast.Module] = {}
    for path in files:
        try:
            trees[path] = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
    if not trees:
        print("attrs: nothing to read")
        return 0

    classes = {node.name for tree in trees.values() for node in ast.walk(tree)
               if isinstance(node, ast.ClassDef)}
    members: dict[str, set[str]] = {name: set() for name in classes}
    bases: dict[str, set[str]] = {}
    for tree in trees.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases.setdefault(node.name, set()).update(
                    base.id for base in node.bases
                    if isinstance(base, ast.Name) and base.id in classes)
        for cls, own in _class_members(tree).items():
            members.setdefault(cls, set()).update(own)
    # A subclass answers everything its repo-defined parents answer.  Skipping this turns every inherited
    # method into a finding, which is how the first run reported `_flavors.append`-shaped noise next to
    # `_open_settings_window` calls that resolve fine in Python.  Non-repo bases (abc.ABC, Exception) are
    # simply absent, which is correct: nothing is known about them, and absence never produces a finding.
    def with_ancestors(cls: str, seen: frozenset[str] = frozenset()) -> set[str]:
        if cls in seen:
            return set()
        own = set(members.get(cls, set()))
        for parent in bases.get(cls, ()):
            own |= with_ancestors(parent, seen | {cls})
        return own

    members = {cls: with_ancestors(cls) for cls in classes}
    hush = _attributes_assigned_somewhere(list(trees.values()))

    problems: list[str] = []
    for path, tree in trees.items():
        bound, containers = _bindings(tree, classes)
        for line, message in check_tree(tree, members, hush, bound, containers):
            problems.append(f"{path}:{line}: {message}")

    for line in sorted(set(problems))[:40]:
        print(line)
    if len(set(problems)) > 40:
        print(f"  ... {len(set(problems)) - 40} more; this checker is a hint, not a gate")
    if not args.quiet:
        print(f"attrs: {len(trees)} file(s), {len(classes)} repo class(es), "
              f"{len(set(problems))} suspect attribute read(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
