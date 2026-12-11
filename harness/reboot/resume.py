"""Resume bookkeeping for test runs that span a reboot.

A reboot kills the pytest process.  The next boot starts pytest again (see
:mod:`harness.reboot.autostart`), so the resumed process has to know which
tests already ran and which ones still need to.  Completion records live next
to the run artifacts, which survive the reboot::

    <run-dir>/resume/completed.json   # {"completed": {"nodeid": "passed", ...}}
    <run-dir>/resume/attempts         # incremented by the resume wrapper

The logic is intentionally package-agnostic: any test suite can use it.
"""

from __future__ import annotations

import json
from pathlib import Path

from harness.artifacts.manifest import durable_write_text

__all__ = [
    "load_completed",
    "load_completed_messages",
    "record_completed",
    "resume_dir",
]


#: Failure reasons are kept short: they are quoted in the run report, and this
#: file is rewritten (and fsynced) after every test, before a reboot.  The limit
#: matches what the report flattens a reason down to (``conftest._report_reason``)
#: so nothing is cut off twice, differently.
_MAX_REASON = 800


def resume_dir(run_dir: Path | str) -> Path:
    directory = Path(run_dir) / "resume"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _completed_path(run_dir: Path | str) -> Path:
    return resume_dir(run_dir) / "completed.json"


def load_completed(run_dir: Path | str) -> dict[str, str]:
    """Return a mapping of node id -> outcome for completed tests.

    Backwards-compatible: old format stored a list of node ids, which is
    converted to {nodeid: "passed"}.
    """
    path = _completed_path(run_dir)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    values = loaded.get("completed") if isinstance(loaded, dict) else None
    if isinstance(values, list):
        # Old format: list of node ids → assume passed.
        return {str(v): "passed" for v in values}
    if isinstance(values, dict):
        return {str(k): str(v) for k, v in values.items()}
    return {}


def load_completed_messages(run_dir: Path | str) -> dict[str, str]:
    """Return node id -> failure reason for tests that failed before a reboot.

    A completed test is not re-run on the next boot: its result is replayed from
    ``completed.json``.  Without the reason stored alongside the outcome, the
    replay can only say that it failed, and that placeholder then overwrites the
    real assertion text in the manifest - which is the one line worth reading in
    the report.  The run of 2026-12-11 lost ``brightness changed: before=1
    after=8`` this way, replaced by "Failed in previous run before reboot".
    """
    path = _completed_path(run_dir)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    values = loaded.get("messages") if isinstance(loaded, dict) else None
    if not isinstance(values, dict):
        return {}
    return {str(k): str(v) for k, v in values.items()}


def record_completed(
    run_dir: Path | str,
    nodeid: str,
    outcome: str = "passed",
    message: str | None = None,
) -> None:
    """Record ``nodeid`` as completed with the given outcome.

    Pass ``message`` when the outcome is a failure so the reason survives the
    reboot that follows.  The record is flushed on every call so a reboot in the
    middle of the run cannot lose progress.
    """
    path = _completed_path(run_dir)
    completed = load_completed(run_dir)
    messages = load_completed_messages(run_dir)
    reason = (message or "").strip()[:_MAX_REASON] if outcome == "failed" else ""
    before = (completed.get(nodeid), messages.get(nodeid))
    completed[nodeid] = outcome
    if reason:
        messages[nodeid] = reason
    elif outcome != "failed":
        # A pass means there is nothing to explain any more; a failure recorded
        # without a message must leave the existing reason alone, not erase it.
        messages.pop(nodeid, None)
    if before == (completed[nodeid], messages.get(nodeid)):
        return
    payload = json.dumps({"completed": completed, "messages": messages}, indent=2) + "\n"
    # Durable + atomic so a reboot seconds after a test completes cannot lose
    # the record (which would re-run an already-finished test).  Also fsyncs
    # the directory so the rename survives.
    durable_write_text(path, payload)
