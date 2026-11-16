"""Regenerate the report for an existing run directory.

    python -m harness.report <run-dir> [reason]

A run that spans reboots never reaches ``pytest_sessionfinish`` on the boot that
reboots, so if the resume loop gives up there is no report at all — the thing
that would explain what passed and what never ran.  The resume wrapper calls
this on that path, and it is equally useful by hand after a Ctrl-C.

Results come from the manifest's recorded pytest outcomes; anything missing is
backfilled from the resume ledger (``<run-dir>/resume/completed.json``), which
holds a verdict for every test that reached one on *any* boot.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ..artifacts import RunArtifacts
from .writer import ReportWriter

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m harness.report <run-dir> [reason]", file=sys.stderr, flush=True)
        return 2
    run_dir = Path(argv[0]).expanduser().resolve()
    reason = " ".join(argv[1:]) or "run ended without finalizing"
    if not run_dir.is_dir():
        print(f"report: not a run directory: {run_dir}", file=sys.stderr, flush=True)
        return 2

    try:
        run = RunArtifacts.load(run_dir)
    except Exception as error:
        print(f"report: could not load run: {error}", file=sys.stderr, flush=True)
        return 1

    # Backfill verdicts from the resume ledger so the report covers the boots
    # that were killed by a reboot instead of finishing cleanly.
    metadata = run.manifest.metadata
    results = dict(metadata.get("pytest_results") or {})
    try:
        from ..reboot.resume import load_completed

        for nodeid, outcome in load_completed(run_dir).items():
            results.setdefault(nodeid, outcome)
    except Exception as error:
        print(f"report: resume ledger unavailable: {error}", flush=True)

    # "Not run" comes from what the run collected, minus what reached a verdict.
    collected = list(metadata.get("pytest_collected") or [])
    not_run = [nodeid for nodeid in collected if nodeid not in results]
    if not collected:
        not_run = list(metadata.get("pytest_not_run") or [])

    metadata["pytest_results"] = results
    metadata["pytest_not_run"] = not_run
    metadata["aborted"] = reason
    try:
        run._save()
    except Exception as error:
        print(f"report: could not update manifest: {error}", flush=True)

    print(f"report: {reason}; {len(results)} test(s) have verdicts", flush=True)
    ReportWriter(run).write_text()
    ReportWriter(run).archive()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
