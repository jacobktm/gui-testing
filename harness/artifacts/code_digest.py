"""One definition of "the code that produced this verdict", shared by the runner and the deployer.

A bundle records a digest of the code it ran so that a later reader can tell whether two runs were made by the
same tree - the need was measured on 2026-12-22, when a batch of COSMIC Settings tests failed with an error that
had already been fixed locally because `rsync -a` compared mtimes and skipped the changed file: the box was
running old code while the checkout said otherwise.  `scripts/deploy.sh` then proves a deploy by comparing that
digest **here** with the same digest **there**.

Which is only sound if there is one definition.  Until this module there were two, and they disagreed in a way
that looks like a tampered box rather than a bug: `conftest._code_digest` hashed `tests` **last** (the dirs
first, then the loose files, then `tests` appended), while `deploy.sh` hashed it in list order, in the middle.
Same 144 files, same contents, different number - `144 ee31d744f2f402e1` recorded in the bundle against
`144 45196523f67d5448` printed by the deploy of that same tree (measured 2026-12-25).  A reader comparing them
would have thrown away a good run's results.

So: this file is the definition, and both callers call it.  It imports nothing from this repository and only
`hashlib`/`pathlib` from the standard library, because the deployer runs it with the **system** `python3` on a
box that has no virtualenv activated - and a digest module that cannot be imported where it is needed is a
digest module that gets re-implemented.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

#: directories whose contents decide a verdict.  `docs/` is deliberately absent: it cannot change a result.
#: `tests` is present because a changed assertion changes a verdict just as much as changed code - and it is in
#: this position on purpose: the order the files are hashed in is part of the value, so a caller that gathers
#: the same set in a different order gets a different number.
CODE_DIGEST_DIRS = ("harness", "handlers", "workflows", "scripts", "probes", "tests")
#: the files outside those directories that decide it - the fixtures, the markers, the run entry points
CODE_DIGEST_FILES = ("conftest.py", "pytest.ini", "pyproject.toml", "setup.sh", "pytest.sh")
#: shell as well as python.  The shell under `scripts/` decides what a run does - the session gate, the launch
#: chain, the permission grant - and a `*.py`-only digest let a rewritten `scripts/` file through with
#: "code matches" printed (measured 2026-12-24, `grant_screenshot_permission.sh`).
CODE_DIGEST_SUFFIXES = (".py", ".sh")


def digest_dir_files(base: Path) -> list[Path]:
    """The digest-bearing files under one directory, sorted, `__pycache__` excluded."""
    if not base.is_dir():
        return []
    return sorted(path for path in base.rglob("*")
                  if path.suffix in CODE_DIGEST_SUFFIXES and "__pycache__" not in path.parts)


def code_files(root: Path) -> list[tuple[str, Path]]:
    """`(relative path, path)` for every file the digest covers, **in the order the digest is computed**.

    The order is part of the value, which is the whole reason this function exists: two callers that gather the
    same set in a different order get different numbers and both believe they are comparing correctly.
    """
    root = Path(root)
    found: list[tuple[str, Path]] = []
    for name in CODE_DIGEST_DIRS:
        found.extend((path.relative_to(root).as_posix(), path) for path in digest_dir_files(root / name))
    for name in CODE_DIGEST_FILES:
        path = root / name
        if path.is_file():
            found.append((name, path))
    return found


def code_digest(root: Path) -> dict:
    """`{"algorithm", "files", "digest"}` for the tree at `root`.

    Content, not mtime: a copy that preserves timestamps is exactly the case that fooled `rsync -a` the first
    time.  A file that cannot be read is folded into the digest as an explicit marker rather than skipped,
    because a digest that silently drops a file is a digest that says "same code" about different code.
    """
    root = Path(root)
    digest = hashlib.sha256()
    files = code_files(root)
    for relpath, path in files:
        try:
            payload = path.read_bytes()
        except OSError:
            digest.update(f"{relpath}:unreadable".encode("utf-8"))
            continue
        digest.update(f"{relpath}\0{path.stat().st_size}\0{hashlib.sha256(payload).hexdigest()}\n".encode())
    return {"algorithm": "sha256", "files": len(files), "digest": digest.hexdigest()[:16]}


def summary_line(root: Path) -> str:
    """The one-line form `deploy.sh` compares on both sides: `"<file count> <digest>"`."""
    summary = code_digest(root)
    return f"{summary['files']} {summary['digest']}"


if __name__ == "__main__":
    import sys

    print(summary_line(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")))
