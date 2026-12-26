import os
import subprocess
import sys
from pathlib import Path

import pytest

from harness.artifacts import KeepFailures, KeepLast, RetentionPlan, RunArtifacts, STATUS_SKIPPED
from harness.artifacts.code_digest import code_digest, code_files
from harness.reboot import (
    ATTEMPT_OVERHEAD,
    NO_PROGRESS_LIMIT,
    attempt_budget,
    finish_reboot,
    load_completed,
    load_completed_messages,
    prepare_reboot,
    record_completed,
)

PROGRAMS = ["system76-power", "cosmic-settings"]

__all__ = [
    "PROGRAMS",
    "pytest_addoption",
    "pytest_collection_modifyitems",
    "pytest_collection_finish",
    "pytest_configure",
    "pytest_runtest_makereport",
    "pytest_sessionfinish",
    "pytest_terminal_summary",
    "artifacts",
    "artifacts_root",
]

RESUME_ENV = "GUI_TESTING_RESUME_RUN"


def _repo_root() -> Path:
    return Path(__file__).resolve().parent


def _artifacts_root(config) -> Path:
    root = os.environ.get("GUI_TESTING_ARTIFACTS")
    if root:
        return Path(root)
    try:
        import json

        config_path = _repo_root() / "config.json"
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("artifacts_root"), str):
                return Path(data["artifacts_root"])
    except Exception:
        pass
    return _repo_root() / "artifacts"


def _requested_resume_dir(config) -> Path | None:
    value = config.getoption("resume_run") or os.environ.get(RESUME_ENV)
    if not value:
        return None
    path = Path(value).expanduser().resolve()
    return path if path.is_dir() else None


def _ensure_run(config) -> RunArtifacts:
    """Return this session's run, creating or reloading it on demand.

    A resumed session (after a reboot) reloads the previous run directory so
    evidence and per-item state stay in one place.
    """
    run = getattr(config, "_gui_run", None)
    if run is not None:
        return run
    root = _artifacts_root(config)
    root.mkdir(parents=True, exist_ok=True)
    if config._gui_resume_dir is not None:
        run = RunArtifacts.load(config._gui_resume_dir, root=root)
    else:
        run = RunArtifacts.create(
            root,
            metadata={
                "cwd": os.getcwd(),
                "argv": list(sys.argv),
                "env": {
                    "XDG_SESSION_TYPE": os.environ.get("XDG_SESSION_TYPE"),
                    "XDG_CURRENT_DESKTOP": os.environ.get("XDG_CURRENT_DESKTOP"),
                    "WAYLAND_DISPLAY": os.environ.get("WAYLAND_DISPLAY"),
                    "DISPLAY": os.environ.get("DISPLAY"),
                },
                "display": _display_metadata(),
                "code_digest": _code_digest(),
                "git": _git_revision(),
            },
        )
    config._gui_run = run
    # Announce the bundle, in the log, in a form a caller can grep.  Without this, the only way to find "the
    # bundle this run produced" is the newest directory under the artifacts root - and that reads the *previous*
    # run's bundle whenever the run being watched never created one.  Measured 2026-12-26 on 10.17.91.235: the
    # arm step failed, `pytest.sh` refused to run, and a collector built on `ls -1dt | head -1` printed the
    # earlier bundle's report as if it were the new run's verdict.  One line naming the directory makes "no
    # bundle was produced" a distinguishable outcome, which is the whole difference between a missing result and
    # a borrowed one.
    print(f"GUI testing: RUN_DIR={run.run_dir}", flush=True)
    # From here on every completed test is recorded against this run, so a
    # later boot can skip it.
    config._gui_resume_dir = run.run_dir
    return run


# The digest of "the code that produced this verdict" is defined once, in
# `harness/artifacts/code_digest.py`, and `scripts/deploy.sh` calls that same definition on both sides of a
# deploy.  It used to have two: conftest hashed `tests` **last** while the deployer hashed it in list order, so
# one tree produced `144 ee31d744f2f402e1` in the bundle and `144 45196523f67d5448` from `deploy.sh`
# (measured 2026-12-25).  Nothing was wrong with the box - two definitions of one idea were, and a reader
# comparing the two numbers would have thrown away a good run.


def _code_digest() -> dict:
    """A content digest of the code under test, recorded in every run bundle.

    Measured 2026-12-22: a batch of COSMIC Settings tests failed with an error that had already been fixed
    locally, because `rsync -a` compared mtimes and skipped the fixed file - the box ran old code while the
    checkout said otherwise.  A digest in the bundle makes that class of confusion checkable after the fact:
    two runs that claim the same version either agree or do not.

    The computation itself is in `harness/artifacts/code_digest.py` so that `scripts/deploy.sh` compares a
    deploy against the number this function records, rather than against its own re-implementation.
    """
    summary = code_digest(_repo_root())
    print(f"[code] {summary['files']} files, digest {summary['digest']}", flush=True)
    return summary


def _compile_problems() -> list[str]:
    """`file:line: message` for every digest-covered file that will not compile.

    In memory, deliberately: `compile()` imports nothing, executes nothing from the tree and writes no `.pyc`.
    The point is only to know that a file is unreadable by Python before a session has been armed and a window
    has been opened.

    Only `.py` files, even though the digest also covers `.sh` - a shell script read as Python is a SyntaxError
    about the wrong language, and a gate that reports `grant_screenshot_permission.sh` as broken is a gate that
    will be switched off.  `pytest.sh` already refuses to start on shell that `bash -n` rejects.

    What this cannot catch is a broken `conftest.py`, because pytest has to load that file in order to run this
    check.  That case is `scripts/check_imports.py` in `pytest.sh`, which parses the whole tree before pytest is
    invoked at all; this is the layer for the long batches that call pytest directly.
    """
    problems: list[str] = []
    for relpath, path in code_files(_repo_root()):
        if path.suffix != ".py":
            continue
        try:
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
        except SyntaxError as error:
            problems.append(f"{relpath}:{error.lineno or '?'}: {error.msg}")
        except (OSError, UnicodeDecodeError, ValueError):
            continue
    return problems


def _git_revision() -> dict:
    """The commit this checkout is at, when it is a git checkout.

    The lab boxes hold copies, not clones, so `git` usually reports nothing there - which is exactly
    why `code_digest` exists.
    """
    import subprocess

    try:
        done = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(_repo_root()),
                              capture_output=True, text=True, timeout=5)
    except Exception:
        return {"available": False}
    if done.returncode != 0:
        return {"available": False}
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=str(_repo_root()),
                           capture_output=True, text=True, timeout=10)
    return {"available": True, "commit": done.stdout.strip(),
            "dirty": bool(dirty.stdout.strip())}


def _display_metadata() -> dict:
    """What the display layer believes, recorded once per run.

    Every GUI coordinate in a run is scaled from the flavor's coordinate source
    to the panel size, so a bundle that does not say which panel size was used
    cannot be reviewed: a "GUI test failed" verdict means something different if
    the harness thought a 3840x2400 panel was 1920x1080.  This also warms the
    geometry cache from the launching environment, before any test needs it.
    """
    info: dict = {}
    try:
        from harness.display.wayland import candidate_sockets, ensure_wayland_display

        display, note = ensure_wayland_display()
        info["wayland_display"] = display
        info["wayland_note"] = note
        info["wayland_sockets"] = candidate_sockets()
    except Exception as exc:
        info["wayland_error"] = str(exc)
    try:
        from harness.display.x11 import ensure_x_display, server_sockets

        xdisplay, xnote = ensure_x_display()
        info["x11_display"] = xdisplay
        info["x11_note"] = xnote
        info["x11_sockets"] = server_sockets()
    except Exception as exc:
        info["x11_error"] = str(exc)
    try:
        from harness.gui import coords as _coords

        width, height = _coords.get_display_resolution()
        info["resolution"] = [width, height]
        info["geometry_source"] = _coords.LAST_GEOMETRY_SOURCE
    except Exception as exc:
        info["resolution_error"] = str(exc)
    try:
        from harness.platform import detect_platform, get_flavor_for_os_id

        info["os_id"] = detect_platform().os_id
        info["coord_source"] = list(get_flavor_for_os_id(info["os_id"]).get_coord_source())
    except Exception as exc:
        info["flavor_error"] = str(exc)
    return info


def _report_reason(report) -> str:
    """The assertion or skip message behind a report entry, flattened and capped.

    ``report.longrepr`` is several shapes depending on how the test ended: for a
    failure, an ``ExceptionRepr`` whose ``reprcrash.message`` is the assertion
    line; for a bare ``pytest.skip("...")``, a ``(path, lineno, reason)`` tuple;
    for a skip marker, a string.  The report wants one readable line either way,
    and the full traceback stays in the run's captured output.
    """
    longrepr = getattr(report, "longrepr", None)
    if longrepr is None:
        return ""
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        text = str(longrepr[2])
    else:
        crash = getattr(longrepr, "reprcrash", None)
        text = str(crash.message) if crash is not None else str(longrepr)
    text = " ".join(line.strip() for line in text.splitlines() if line.strip())
    return text[:800]


def _resolve_item_statuses(run, results: dict[str, str]) -> list[str]:
    """Set each still-unknown evidence entry from the tests that wrote it.

    An entry is created the moment a workflow records its first piece of
    evidence, which for a reboot test is on the boot *before* a verdict exists.
    The per-test stamping in :func:`pytest_runtest_makereport` only sees entries
    added during the current boot, so the run of 2026-12-11 left twelve graphics
    transitions ``unknown`` although all twelve passed - and one unknown entry is
    enough to make the whole run ``unknown`` (:func:`_derive_status`).  Entries
    record the node ids that wrote them (:meth:`RunArtifacts._note_test`), so
    this can settle them against the cross-boot verdicts.

    Entries a workflow already settled keep what they said.  An entry with no
    passing verdict behind every test that wrote it stays unknown, which is the
    honest answer - a test that wrote evidence and then skipped did not verify
    anything - and its id is returned so the report can name it.
    """
    unresolved: list[str] = []
    for entry in run.manifest.tests:
        if entry.get("status", "unknown") != "unknown":
            continue
        verdicts = [results.get(nodeid) for nodeid in (entry.get("tests") or [])]
        known = [verdict for verdict in verdicts if verdict]
        if any(verdict in ("failed", "error") for verdict in known):
            entry["status"] = "failed"
        elif known and all(verdict == "passed" for verdict in known):
            entry["status"] = "passed"
        elif known and any(verdict == "passed" for verdict in known):
            # Written by more than one test and at least one of them verified it:
            # the evidence stands, and a co-writing test that capability-skipped
            # (a shared item id like ``gui.graphics_transitions`` on a flavor with
            # no graphics UI) does not retroactively unprove it.
            entry["status"] = "passed"
        elif known and all(verdict == "skipped" for verdict in known):
            # Not a failure and not unresolved: this item was deliberately not
            # checked on this machine, which is a normal outcome for
            # capability-gated checks. Counting it unresolved would make every
            # non-switchable run report "unknown" for the 24 graphics items it
            # correctly skipped.
            entry["status"] = STATUS_SKIPPED
        else:
            unresolved.append(entry.get("id", ""))
    return unresolved


def _finalize_run(config) -> None:
    run = getattr(config, "_gui_run", None)
    if run is None or getattr(config, "_gui_finalized", False):
        return
    config._gui_finalized = True

    # The report and the run status are driven by the pytest outcomes
    # themselves.  completed.json holds every test that reached a call-phase
    # verdict on *any* boot of this run; _gui_pytest_results holds this boot's
    # verdicts for every phase (including tests re-reported from the resume
    # override, whose verdicts re-enter via the completed ledger).
    results: dict[str, str] = {}
    try:
        results.update(load_completed(run.run_dir))
    except Exception as error:
        print(f"report: could not load completed ledger: {error}", flush=True)
    results.update(getattr(config, "_gui_pytest_results", {}))
    collected = list(getattr(config, "_gui_collected_nodeids", []))
    if not collected:
        collected = list(run.manifest.metadata.get("pytest_collected") or [])
    not_run = [nodeid for nodeid in collected if nodeid not in results]
    deselected = list(getattr(config, "_gui_deselected_nodeids", []))

    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    for verdict in results.values():
        counts[verdict] = counts.get(verdict, 0) + 1
    counts["not_run"] = len(not_run)
    if deselected:
        counts["deselected"] = len(deselected)
    unresolved = _resolve_item_statuses(run, results)
    unknown_items = sum(
        1 for entry in run.manifest.tests
        if entry.get("status", "unknown") == "unknown"
    )

    # A run only "passed" if every collected test actually ran and none
    # failed; leftover unknown evidence, un-run tests, or an all-skipped
    # session are all "unknown", which KeepFailures treats as non-passing.
    if counts["failed"] or counts["error"]:
        run_status = "failed"
    elif counts["not_run"] or unknown_items or not (counts["passed"] or counts["failed"]):
        run_status = "unknown"
    else:
        run_status = "passed"

    run.manifest.metadata["pytest_results"] = results
    run.manifest.metadata["pytest_not_run"] = not_run
    run.manifest.metadata["pytest_deselected"] = deselected
    if unresolved:
        # Named rather than counted: "the run is unknown because these items have
        # no verdict behind them" is actionable, "there are 3 unknowns" is not.
        run.manifest.metadata["pytest_unresolved_items"] = unresolved
    try:
        plan = RetentionPlan((KeepLast(10), KeepFailures()))
        run.finalize(status=run_status, summary=counts, retention_plan=plan)
    except Exception as error:
        print(f"report: finalize failed ({error}); retrying without retention", flush=True)
        try:
            run.finalize(status=run_status, summary=counts)
        except Exception as error2:
            print(f"report: finalize failed entirely: {error2}", flush=True)
    try:
        from harness.report import ReportWriter
        ReportWriter(run).write_text()
        ReportWriter(run).archive()
    except Exception as error:
        print(f"report: writing/archiving failed: {error}", flush=True)


def pytest_addoption(parser):
    parser.addoption(
        "--resume-run",
        action="store",
        default=None,
        metavar="DIR",
        help="resume a previous artifact run directory after a reboot",
    )


def pytest_configure(config):
    # Refuse to run at all on the machine the harness is written on.  This is first, before
    # anything below, because everything below has side effects: idle settings, a screenshot
    # portal permission write (`busctl … SetPermission screenshot … granted`), the recorded
    # graphics mode, and the sessionfinish restore that can switch it back.  Measured 2026-12-21:
    # `pytest tests/test_display_randr.py` on the workstation - a file that touches no desktop -
    # still reached `pytest_configure` and performed the permission write and the graphics-mode
    # read, because those live in the session machinery and not in the tests.  Unit tests are not a
    # safe way to run framework code locally either; framework code runs on a lab box.
    local_workstation = False
    try:
        from harness.reboot.idle import is_dev_workstation

        local_workstation = is_dev_workstation()
    except Exception as error:  # a failed probe must not block a lab box
        print(f"[local-guard] workstation detection failed, proceeding: {type(error).__name__}: "
              f"{error}", flush=True)
    if local_workstation:
        pytest.exit(
            "not running here: this machine has a global 192.168.* address, which is the "
            "workstation the harness is written on, not a lab test box. No settings, permissions "
            "or power state on this machine will be changed. Run the suite on a test box "
            "(10.17.*), or set GUI_TESTING_ALLOW_LOCAL=1 if this really is the machine to test on.",
            returncode=2,
        )

    # Nothing else in this session can be trusted if one file in the tree will not compile, and the
    # alternative proved worse: on 2026-12-25 a malformed f-string in `harness/gui/slider.py` reached a lab box
    # and the run died at conftest import with `f-string: expecting '}'` - after the box had been armed and a
    # probe had opened the Settings window, so the batch produced a traceback and no evidence.
    # `scripts/check_imports.py` reports that error, but only for a run that goes through `pytest.sh`, and the
    # long batches are run by invoking pytest directly.  This is the same check where it cannot be skipped. It
    # compiles in memory: nothing is imported, nothing from the tree is executed, and no `.pyc` is written.
    problems = _compile_problems()
    if problems:
        print("Refusing to start: this checkout does not compile.", flush=True)
        for line in problems:
            print(f"  {line}", flush=True)
        pytest.exit("tree does not compile", returncode=2)

    # Keep the screen from blanking/locking for the duration of the run.
    # Saving is idempotent so a resumed run (fresh process after a reboot)
    # re-applies the settings without clobbering the user's originals.
    try:
        from harness.reboot.idle import disable_idle, save_idle_state

        save_idle_state()
        report = disable_idle()
        config._gui_idle_report = report
        for err in report["errors"]:
            print(f"[idle] ERROR: {err}", flush=True)
        if not report["applied"] or report["readback_ok"] is False:
            print("[idle] WARNING: idle protection is NOT active — GUI tests may hit a locked screen", flush=True)
    except Exception as error:  # never fail a run over this
        print(f"[idle] setup failed: {type(error).__name__}: {error}", flush=True)

    # Cache display geometry early (before any GUI tests run).
    # Force re-detection on resumed runs (after reboot).
    try:
        from harness.gui.coords import cache_display_geometry
        force = os.environ.get("GUI_TESTING_RESUMED") == "1"
        cache_display_geometry(force=force)
    except Exception:
        pass
    # Pre-grant screenshot permission on COSMIC to avoid dialog during tests.
    try:
        subprocess.run(
            [
                "busctl", "--user", "call",
                "org.freedesktop.impl.portal.PermissionStore",
                "/org/freedesktop/impl/portal/PermissionStore",
                "org.freedesktop.impl.portal.PermissionStore",
                "SetPermission",
                "sbssas", "screenshot", "false",
                "com.system76.CosmicScreenshot", "screenshot", "1", "granted",
            ],
            capture_output=True, text=True, timeout=10,
        )
    except Exception:
        pass

    # Save original graphics mode before tests run (for cleanup restore).
    try:
        from handlers.system76_power import System76Power
        from handlers.system76_power.power_state import save_original_graphics_mode_from
        h = System76Power()
        save_original_graphics_mode_from(h)
    except Exception:
        pass

    # A rebooted run reuses the previous run directory so artifacts and the
    # per-item state survive across the reboot.
    config._gui_resume_dir = _requested_resume_dir(config)
    config._gui_resume_requested = config._gui_resume_dir is not None
    # Track whether this is a resumed (background) run.
    config._gui_resumed = os.environ.get("GUI_TESTING_RESUMED") == "1"
    config._gui_reboot_items = []
    config._gui_reboot_setup = None
    config._gui_reboot_error = None
    config._gui_reboot_finished = False
    # nodeid -> verdict (passed/failed/skipped/error) for this boot's runs,
    # the input to test_report.txt and the run status.
    config._gui_pytest_results = {}
    config._gui_collected_nodeids = []
    # What `-k`/`-m` removed from the selection: recorded apart from the shortfall so a focused run's
    # report does not read like a truncated one (see `pytest_collection_finish`).
    config._gui_deselected_nodeids = []


def pytest_collection_modifyitems(config, items):
    for item in items:
        parts = item.path.parts
        if "tests" not in parts:
            continue
        try:
            program = parts[parts.index("tests") + 1]
        except ValueError:
            continue
        if program in PROGRAMS:
            marker = program.replace("-", "_")
            item.add_marker(getattr(pytest.mark, marker))

    # Tests completed before the reboot are tracked for outcome override.
    # Their test body is replaced with a no-op so they don't re-run, and
    # their result is overridden to passed/failed in pytest_runtest_makereport.
    if config._gui_resume_dir is not None:
        completed = load_completed(config._gui_resume_dir)
        reasons = load_completed_messages(config._gui_resume_dir)
        for item in items:
            if item.nodeid in completed:
                item._completed_outcome = completed[item.nodeid]
                item._completed_message = reasons.get(item.nodeid)
                # Replace test body with no-op to avoid side effects.
                item.runtest = lambda: None

    # Destructive and reboot tests need an explicit opt-in, and the entry point that
    # provides it is `pytest.sh`.  The default used to be "1" - the opposite of the
    # comment above it - and that inversion cost a lab box today: a harness self-test
    # invocation (`pytest tests/ -q`, typed because the files under `tests/` looked like
    # unit tests) collected the brightness-across-reboot and switchable-graphics tests, so
    # conftest armed autologin and a resume unit, and the next boot replayed **all 185
    # collected tests** - GPU transitions, reboots, the lot - unattended for 40 minutes
    # while the operator believed the box was idle.  A resumed run re-exports this through
    # its own wrapper, so `pytest.sh` runs are unaffected.
    if os.environ.get("RUN_DESTRUCTIVE_TESTS", "0") != "1":
        skip_destructive = pytest.mark.skip(
            reason="destructive/state-changing test (including every reboot test); run it through "
            "./pytest.sh, which arms the recovery unit, the resume budget and the busy-checks, "
            "or set RUN_DESTRUCTIVE_TESTS=1 deliberately"
        )
        for item in items:
            if item.get_closest_marker("destructive") or item.get_closest_marker("reboot"):
                item.add_marker(skip_destructive)

    # Remember which reboot tests will actually execute, so the session can
    # prepare autologin/resume only when it is needed.
    config._gui_reboot_items = [
        item.nodeid
        for item in items
        if item.get_closest_marker("reboot") and not item.get_closest_marker("skip")
    ]

    # Run the idle-guard test first: if idle/lock protection never took
    # effect, nothing GUI later in the run can be trusted, and a reboot test
    # must not start only to strand a locked session mid-multi-boot-run.
    # Run screenshot permission test next (grants permission for all later
    # screenshots).
    # Run graphics power toggle tests last (they can leave the GPU in a bad
    # state that affects subsequent tests).
    def _sort_key(item):
        name = getattr(item, "name", "") or ""
        if "idle_protection" in name:
            return -2
        if "screenshot_permission" in name:
            return -1
        if "graphics_power" in name:
            return 1
        return 0

    items.sort(key=_sort_key)
    # Remember what this boot collected so the report can flag tests that
    # never ran (interrupted session, killed reboot, collection gaps).
    config._gui_collected_nodeids = [item.nodeid for item in items]


def pytest_collection_finish(session):
    """Record what will really execute, then prepare autologin + resume iff a reboot test will."""
    config = session.config
    # `-k`/`-m` deselection happens in pytest's own `collection_modifyitems` hookwrapper, which runs
    # *after* the one above, so `session.items` here is the selection that will actually execute.  The
    # distinction is the report's, not a detail: `not_run` exists to catch a run cut short by a boot
    # that never came back, and a focused run asks for a subset on purpose.  Measured 2026-12-26 on
    # 10.17.91.235, `./pytest.sh cosmic-settings -k "top_panel_clock or ... or amplification"`:
    # 4 items ran clean and the report said `passed: 4, not_run: 29, total: 33`, `Run status: unknown` -
    # the 29 deselections were listed as un-run work, which is exactly what that field is supposed to
    # mean when something went wrong.  So the shortfall and the caller's choice are recorded apart.
    selected = {item.nodeid for item in session.items}
    config._gui_deselected_nodeids = [
        nodeid for nodeid in config._gui_collected_nodeids if nodeid not in selected
    ]
    config._gui_collected_nodeids = [item.nodeid for item in session.items]
    if getattr(config.option, "collectonly", False):
        return
    will_reboot = bool(config._gui_reboot_items)
    if not will_reboot and not config._gui_resume_requested and not getattr(config, "_gui_resumed", False):
        return

    run = _ensure_run(config)
    # Refresh the "run in progress" marker on every boot of a multi-boot run
    # (this hook runs on resumed runs too), so the boot-time recovery unit
    # leaves the harness setup alone while the run is live.
    try:
        from harness.reboot.recovery import mark_run_active
        mark_run_active(run.run_dir)
    except Exception as error:
        print(f"GUI testing: run marker failed: {error}", flush=True)
    # Record what this run collects.  A boot that reboots never reaches
    # sessionfinish, so without this the report of an aborted run cannot say
    # which tests never ran — and "not run" is exactly what a truncated
    # switchable-graphics run needs spelled out.
    try:
        run.manifest.metadata["pytest_collected"] = list(getattr(config, "_gui_collected_nodeids", []))
        run.manifest.metadata["pytest_deselected"] = list(getattr(config, "_gui_deselected_nodeids", []))
        run._save()
    except Exception as error:
        print(f"GUI testing: could not record collection: {error}", flush=True)
    # On a resumed run the autologin config and resume unit are already in
    # place from the initial run, so skip the (privileged) setup step.
    if config._gui_resume_requested or getattr(config, "_gui_resumed", False):
        config._gui_reboot_setup = None
        return
    # If pytest.sh already did the privileged autologin setup, only install
    # the resume unit here (no sudo needed).
    budget = attempt_budget(len(config._gui_reboot_items))
    print(
        f"GUI testing: resume budget {budget} boots "
        f"({len(config._gui_reboot_items)} reboot tests + {ATTEMPT_OVERHEAD} overhead); "
        f"gives up after {NO_PROGRESS_LIMIT} boots that complete no test",
        flush=True,
    )
    if os.environ.get("GUI_TESTING_SETUP_DONE") == "1":
        try:
            from harness.reboot import install_resume_unit
            plan = install_resume_unit(
                run.run_dir,
                pytest_args=list(sys.argv[1:]),
                workdir=os.getcwd(),
                python=sys.executable,
                max_attempts=budget,
            )
            config._gui_reboot_setup = None
            if not plan.installed:
                config._gui_reboot_error = plan.reason
        except Exception as error:
            config._gui_reboot_error = f"{type(error).__name__}: {error}"
        return
    try:
        config._gui_reboot_setup = prepare_reboot(
            run.run_dir,
            pytest_args=list(sys.argv[1:]),
            workdir=os.getcwd(),
            python=sys.executable,
            max_attempts=budget,
        )
    except Exception as error:  # preparation is best-effort; never fail the run
        config._gui_reboot_error = f"{type(error).__name__}: {error}"


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    # A reboot the run asked for also stops this process, and systemd gives the
    # unit long enough to reach this function - so "the session finished" does not
    # mean "the run ended".  Tearing the setup down here (autologin, the grant,
    # the resume unit) disarms the boot that is supposed to carry the run on,
    # which is how the run of 2026-12-11 killed itself at its first reboot.  Idle
    # and brightness settings are per-user desktop state and harmless to restore
    # either way, so they are left to the resumed run too: if a reboot is
    # pending, there is nothing to finish.
    try:
        from harness.reboot.system import reboot_requested_this_boot

        run = getattr(config, "_gui_run", None)
        if reboot_requested_this_boot(getattr(run, "run_dir", None)):
            print(
                "CLEANUP: reboot in flight; not finalizing the run and leaving "
                "autologin, the grant and the resume unit armed",
                flush=True,
            )
            return
    except Exception:
        pass
    _finalize_run(config)
    # Restore idle/lock settings
    try:
        from harness.reboot import restore_idle
        restore_idle()
    except Exception:
        pass
    # Restore brightness to max (tests may leave it at min).
    try:
        from harness.brightness import BrightnessHandler
        BrightnessHandler().brightness_up_to_max()
    except Exception:
        pass
    setup = getattr(config, "_gui_reboot_setup", None)
    if os.environ.get("GUI_TESTING_KEEP_REBOOT_SETUP") == "1":
        return
    # Determine the user to clean up for.  On a resumed run, setup is None
    # (we skipped prepare_reboot), but cleanup is still needed.
    username = None
    if setup is not None:
        username = setup.username
    elif (
        getattr(config, "_gui_resumed", False)
        or config._gui_resume_requested
        or os.environ.get("GUI_TESTING_SETUP_DONE") == "1"
    ):
        # Resumed runs skip prepare_reboot, and a pytest.sh run did the setup
        # out-of-process — either way, resolve the user and clean up anyway.
        from harness.reboot import detect_gui_user
        username = detect_gui_user()
    if username is None:
        return
    # A reboot kills this process, so this only runs once the run really
    # finishes (or is interrupted); restore the machine either way.
    # revoke_sudoers=False: the final reboot below still needs the grant;
    # it is removed after the last reboot attempt, and the boot-time recovery
    # unit is the backstop if this process dies to that reboot.
    print("CLEANUP: calling finish_reboot", flush=True)
    try:
        finish_reboot(username=username, revoke_sudoers=False)
        print("CLEANUP: finish_reboot done", flush=True)
    except Exception as e:
        print(f"CLEANUP: finish_reboot EXCEPTION: {e}", flush=True)
        import traceback
        traceback.print_exc()
    except BaseException as e:
        print(f"CLEANUP: finish_reboot BASE EXCEPTION: {e}", flush=True)
        import traceback
        traceback.print_exc()
    config._gui_reboot_finished = True

    # From here on no run is live: drop the marker *before* any of the reboots
    # below, so the boot-time recovery unit finishes the teardown (sudoers
    # revoke included) if the final reboot kills this process first.
    try:
        from harness.reboot.recovery import clear_run_active
        clear_run_active()
    except Exception:
        pass

    # Restore original graphics mode last thing before final reboot.
    try:
        from handlers.system76_power import System76Power
        from handlers.system76_power.power_state import restore_original_graphics_mode
        h = System76Power()
        if restore_original_graphics_mode(h):
            from harness.reboot.system import reboot, wait_for_boot
            reboot(None, require_session=False)
            wait_for_boot(None)
    except Exception:
        pass

    # Final reboot after cleanup (signals test completion to the user).
    # Try multiple methods since sudoers may already be gone.
    if os.environ.get("GUI_TESTING_SETUP_DONE") == "1":
        print("CLEANUP: triggering final reboot", flush=True)
        rebooted = False
        for cmd in (["systemctl", "reboot"], ["sudo", "-n", "systemctl", "reboot"], ["sudo", "-n", "reboot", "-f"], ["reboot"]):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                print(f"CLEANUP: reboot {cmd} rc={r.returncode} stderr={r.stderr.strip()}", flush=True)
                if r.returncode == 0:
                    rebooted = True
                    break
            except Exception as e:
                print(f"CLEANUP: reboot {cmd} exception: {e}", flush=True)
        # Give the reboot a moment to start.
        import time
        time.sleep(5)

    # Clean up passwordless sudoers rule if pytest.sh created one.
    if os.environ.get("GUI_TESTING_SETUP_DONE") == "1":
        print("CLEANUP: removing sudoers rule", flush=True)
        try:
            from harness.reboot.helper import priv_cleanup_sudoers
            print(f"CLEANUP: sudoers cleanup: {priv_cleanup_sudoers()}", flush=True)
        except Exception as e:
            print(f"CLEANUP: sudoers cleanup exception: {e}", flush=True)


@pytest.fixture(scope="session")
def artifacts_root(pytestconfig):
    root = _artifacts_root(pytestconfig)
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture(scope="session")
def artifacts(pytestconfig):
    return _ensure_run(pytestconfig)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item) -> None:
    """Tell the artifact store which test is about to write evidence.

    This is what lets a verdict be attached to evidence later, including on a
    boot after the one that wrote it (see :meth:`RunArtifacts._note_test`).
    """
    run = getattr(item.config, "_gui_run", None)
    if run is not None:
        run.current_test = item.nodeid


#: What a replayed failure would otherwise say.  The real reason is carried in
#: ``completed.json`` (see :func:`harness.reboot.resume.record_completed`), and a
#: run report that only says "it failed on another boot" is not worth opening.
_REPLAY_REASON = "Failed in previous run before reboot"


def _record_reason(metadata: dict, key: str, nodeid: str, reason: str) -> None:
    """Record why a test failed or was skipped, without losing a better reason.

    Each boot writes its own reasons into the shared manifest metadata, so a
    replayed failure - whose text is :data:`_REPLAY_REASON` - would otherwise
    replace the assertion message recorded on the boot that actually ran the
    test.  The informative one wins.
    """
    bucket = metadata.setdefault(key, {})
    existing = bucket.get(nodeid)
    if existing and existing != _REPLAY_REASON and reason == _REPLAY_REASON:
        return
    bucket[nodeid] = reason


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()

    # Track how many manifest entries existed before this test (for status update).
    if call.when == "setup":
        run = getattr(item.config, "_gui_run", None)
        if run is not None:
            item._manifest_count_before = len(run.manifest.tests)

    # Override outcome for tests completed in a previous run.
    stored_outcome = getattr(item, "_completed_outcome", None)
    if stored_outcome is not None and report.when == "call":
        if stored_outcome == "passed":
            report.outcome = "passed"
        else:
            report.outcome = "failed"
            if not report.longrepr:
                report.longrepr = (
                    getattr(item, "_completed_message", None) or _REPLAY_REASON
                )

    # Feed the per-test verdicts that drive test_report.txt and the run
    # status: the worst outcome across setup/call/teardown wins.
    verdicts = getattr(item.config, "_gui_pytest_results", None)
    if verdicts is not None:
        if report.when == "call":
            recorded = report.outcome
        elif report.outcome == "failed":
            recorded = "error"
        elif report.outcome == "skipped":
            recorded = "skipped"
        else:
            recorded = None
        if recorded in ("passed", "failed", "skipped", "error"):
            severity = {"passed": 1, "skipped": 2, "failed": 3, "error": 3}
            previous = verdicts.get(item.nodeid)
            if previous is None or severity[recorded] >= severity[previous]:
                verdicts[item.nodeid] = recorded

    # Why, not just which.  An outcome list says a test failed; the message that
    # says why is the difference between reading one line of the report and
    # searching a 25-boot log.  Kept short and one per test - the full traceback
    # is still in the run's output.
    if report.outcome in ("failed", "skipped"):
        run = getattr(item.config, "_gui_run", None)
        reason = _report_reason(report)
        if run is not None and reason:
            key = (
                "pytest_failure_messages"
                if report.outcome == "failed"
                else "pytest_skip_reasons"
            )
            _record_reason(run.manifest.metadata, key, item.nodeid, reason)

    # Record completed tests with their actual outcome.
    if report.when == "call" and report.outcome in ("passed", "failed") and stored_outcome is None:
        run_dir = getattr(item.config, "_gui_resume_dir", None)
        if run_dir is not None:
            try:
                record_completed(
                    run_dir,
                    item.nodeid,
                    outcome=report.outcome,
                    message=_report_reason(report) if report.outcome == "failed" else None,
                )
            except Exception as error:
                print(f"GUI testing: could not record completion: {error}", flush=True)
        # Stamp manifest entries *created during this test* with its outcome:
        # those belong to this test's workflow.  Entries that already existed
        # before the test started belong to other tests (or earlier boots of
        # this run) and must never be stamped with this test's outcome —
        # that fabricated passes for tests that never completed.
        try:
            run = getattr(item.config, "_gui_run", None)
            if run is not None:
                before = getattr(item, "_manifest_count_before", 0)
                stamped = False
                for entry in run.manifest.tests[before:]:
                    if entry.get("status", "unknown") == "unknown":
                        entry["status"] = report.outcome
                        stamped = True
                if stamped:
                    run._save()
        except Exception as error:
            print(f"GUI testing: could not stamp manifest entries: {error}", flush=True)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    setup = getattr(config, "_gui_reboot_setup", None)
    if setup is None:
        error = getattr(config, "_gui_reboot_error", None)
        if error:
            terminalreporter.write_sep("-", "reboot test setup")
            terminalreporter.write_line(f"preparation failed: {error}")
        return
    terminalreporter.write_sep("-", "reboot test setup")
    terminalreporter.write_line(setup.describe())
    if getattr(config, "_gui_reboot_finished", False):
        terminalreporter.write_line("autologin restored; resume unit removed")
