"""System-level reboot orchestration (handler-agnostic).

Rebooting the machine and waiting for it to come back are generic workflow
concerns: nothing here knows about any specific handler.  Callers only pass an
artifact ``run_dir`` so a persistent marker can survive the reboot.

Reboot strategy - no long command chains::

    1. ``sudo -n <privileged helper> reboot-graceful`` → orderly shutdown as root:
        systemd stops the display manager and the power daemon, the compositor
        releases the GPU, and the initrd's ``systemd-shutdown`` runs.  Performed by
        the root-owned helper installed by ``pytest.sh``; the sudoers rule grants
        that one fixed command only, so nothing user-writable is ever executed as
        root (see :mod:`harness.reboot.helper`).
    2. ``systemctl reboot``                            → polkit, no sudo needed.
    3. ``sudo -n <privileged helper> reboot``          → kernel reboot(2) syscall,
        which skips step 1 entirely.  Kept because some setups need it, demoted
        because it is the path that stopped coming back.
    4. ``systemctl reboot --force``, ``reboot -f``     → the same abruptness.
    5. SysRq ``b``                                     → last resort, also via the
        helper.

Steps 1-2 come first, and a request that systemd has already accepted is waited
out rather than escalated - see :func:`shutdown_in_flight`.

Why that ordering, from the machine's own records.  The run of 2026-12-11/14 on
the COSMIC machine rebooted 30 times; 12 of those boots end with the initrd's
``systemd-shutdown`` records and all 12 were back up inside 30 s.  The other 18
end at the sudo line for the helper's raw ``reboot`` verb with not one further
record - and four of them did not come back at all until someone forced the power
off, after 9, 20, 103 and 3984 minutes.  An abrupt ``reboot(2)`` on a machine
whose GPU mode was just changed is therefore not dependable in the way this file
once assumed; it is a coin flip whose losing side costs hours of a run, leaves no
trace on a ``loglevel=0`` panel, and gets here by a fallback that used to fire
five seconds after an orderly shutdown that had merely not finished yet.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from harness.artifacts.manifest import durable_write_text

from .helper import HELPER_PATH, priv_sysrq

EPHEMERAL_MARKER = Path("/tmp/gui-testing-reboot-marker")
BOOT_ID_NAME = "boot-id"


def _current_boot_id() -> str | None:
    """Read the current boot ID, or ``None`` if it cannot be read."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except Exception:
        return None


def _boot_id_state_path() -> Path:
    from .recovery import state_dir

    return state_dir() / BOOT_ID_NAME


def setup_autologin(username: str | None = None) -> bool:
    """Enable autologin for the detected GUI user (generic, no handler).

    Skips if pytest.sh already set up autologin (GUI_TESTING_SETUP_DONE=1)
    or if autologin is already enabled (e.g., a resumed run).
    """
    if os.environ.get("GUI_TESTING_SETUP_DONE") == "1":
        print("  [setup_autologin] already done by pytest.sh, skipping", flush=True)
        return True
    try:
        from .session import COSMIC_GREETER_CONFIG, GREETD_CONFIG, _read_privileged

        for cfg in (COSMIC_GREETER_CONFIG, GREETD_CONFIG):
            if cfg.exists():
                text = _read_privileged(cfg)
                if text and "[initial_session]" in text:
                    print("  [setup_autologin] autologin already enabled, skipping", flush=True)
                    return True
    except Exception:
        pass
    try:
        from . import AutologinManager

        result = AutologinManager().enable(username=username)
        print(f"  [setup_autologin] enabled={result.enabled} reason={result.reason}", flush=True)
        return result.enabled
    except Exception as e:
        print(f"  [setup_autologin] exception: {e}", flush=True)
        return False


def _run(cmd: list[str], timeout: float = 30.0):
    print(f"  $ {' '.join(cmd)}", flush=True)
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"    exception: {e}", flush=True)
        return None


def _prepare_markers(run_dir: Path | None) -> dict:
    """Record boot ID and create persistent + ephemeral reboot markers.

    The boot ID is stored three ways so post-reboot confirmation survives the
    abrupt ``reboot(2)`` that follows moments later:

    * in the marker files themselves (persistent one lives in the run dir),
    * in ``~/.local/share/gui-testing/boot-id`` so ``wait_for_boot(None)``
      (no run dir, e.g. the end-of-session reboot) can confirm too,
    * in the in-process ``state`` dict for the per-method checks below.

    All writes are durable (fsync) so they are on disk before the reboot.
    """
    state: dict = {"boot_id_before": _current_boot_id(), "persistent_marker": None}
    boot_id_before = state["boot_id_before"] or "reboot_pending"

    if run_dir is not None:
        try:
            pm = Path(run_dir) / "reboot-marker"
            durable_write_text(pm, boot_id_before)
            state["persistent_marker"] = pm
        except Exception:
            pass
    try:
        durable_write_text(EPHEMERAL_MARKER, boot_id_before)
    except Exception:
        pass
    if state["boot_id_before"] is not None:
        try:
            path = _boot_id_state_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            durable_write_text(path, state["boot_id_before"])
        except Exception:
            pass
    return state


# Commands for a GRACEFUL reboot (systemd shutdown runs; services may save
# state — required when the test semantics depend on a normal shutdown, e.g.
# the brightness-preserved-across-reboot check).
GRACEFUL_REBOOT_CMDS = [
    ["sudo", "-n", str(HELPER_PATH), "reboot-graceful"],  # orderly shutdown as root
    ["systemctl", "reboot"],                              # polkit (no sudo)
    ["sudo", "-n", str(HELPER_PATH), "reboot"],           # force fallback
]

# Two halves of the escalation ladder.  ``ORDERLY_*`` lets systemd stop services
# first, which is what a machine needs after its graphics mode was changed;
# ``FORCE_*`` is the abrupt reboot(2) family, kept for the boxes where an orderly
# shutdown is the thing that cannot finish.
ORDERLY_REBOOT_CMDS = [
    ["sudo", "-n", str(HELPER_PATH), "reboot-graceful"],
    ["systemctl", "reboot"],
]

FORCE_REBOOT_CMDS = [
    ["sudo", "-n", str(HELPER_PATH), "reboot"],            # kernel reboot(2)
    ["systemctl", "reboot", "--force"],
    ["reboot", "-f"],
    ["reboot"],
]

#: Order the ladder is tried in.  ``orderly`` (the default) is the shape the
#: evidence supports; ``raw`` restores the pre-2026-12-15 order, which a run of
#: 2026-12-11 on Pop!_OS 22.04 passed all 53 tests with, so a re-validation of
#: that machine can be told to use it.  Anything unrecognised means orderly.
REBOOT_METHOD_ENV = "GUI_TESTING_REBOOT_METHOD"


def reboot_method() -> str:
    """Which half of the ladder goes first: ``orderly`` or ``raw``."""
    value = (os.environ.get(REBOOT_METHOD_ENV) or "").strip().lower()
    return "raw" if value in ("raw", "force", "abrupt") else "orderly"


def reboot_chain() -> list[list[str]]:
    """The command ladder for this run, in the order it should be tried."""
    if reboot_method() == "raw":
        return [*FORCE_REBOOT_CMDS, *ORDERLY_REBOOT_CMDS]
    return [*ORDERLY_REBOOT_CMDS, *FORCE_REBOOT_CMDS]


def is_orderly_request(cmd: list[str]) -> bool:
    """Whether *cmd* asks for a shutdown that systemd runs itself.

    Such a request is only *accepted* immediately: the machine actually goes down
    over the next minute or two while systemd works through its units.  That is
    why the caller gives it :data:`ORDERLY_CONFIRM_SECS` rather than a few
    seconds, and why :func:`shutdown_in_flight` matters - five seconds into an
    orderly shutdown the old boot ID is still perfectly normal to see.
    """
    if "--force" in cmd or "-f" in cmd:
        return False
    if str(HELPER_PATH) in cmd:
        # The helper is explicit: `reboot` is reboot(2), `reboot-graceful` is systemd.
        return " ".join(cmd).endswith("reboot-graceful")
    return " ".join(cmd) in ("systemctl reboot", "reboot")


# A confirmed reboot is one where the boot ID changed.  How long to wait for
# that before escalating depends entirely on the kind of request that was made.
FORCE_CONFIRM_SECS = 5.0
ORDERLY_CONFIRM_SECS = 150.0

#: How long to wait for a shutdown systemd already owns to restart the machine.
#: Generous on purpose: systemd gives each unit its own stop timeout, so several
#: minutes of "still the same boot" is normal.  Past this point the shutdown has
#: stalled, and the only lever that cannot collide with it is a hard reset.
SHUTDOWN_WAIT_SECS = 300.0

#: systemd writes this while a shutdown it owns is under way.
SHUTDOWN_SCHEDULED_PATH = Path("/run/systemd/shutdown/scheduled")


def shutdown_in_flight() -> bool:
    """Whether systemd has taken ownership of bringing the machine down.

    The bug this exists for is a collision the harness used to cause by itself:
    it asked for an orderly reboot, waited five seconds, saw the old boot ID
    still there - which is normal, systemd is still stopping units - and then
    fired ``reboot(2)`` underneath that shutdown.  Whatever the GPU driver was
    mid-way through doing, the kernel's device shutdown then ran without the
    orderly sequence the request had asked for, which is precisely the shape the
    four stalled boots have: no service-stop records, no initrd shutdown phase,
    nothing after the sudo line.  Once systemd owns the shutdown, escalating can
    only make the machine's state worse, so the caller waits instead.
    """
    return SHUTDOWN_SCHEDULED_PATH.exists()


def mark_reboot_pending(run_dir: Path | None = None) -> dict:
    """Record the current boot ID as the pre-reboot marker *without* rebooting.

    For reboots the harness *waits for* rather than issues — e.g. the
    Pop!_OS 22.04 shell modal that appears after a GUI graphics-mode switch
    — so :func:`wait_for_boot` / :func:`did_reboot` can still confirm the
    machine left this boot.  Call this before triggering the external
    reboot.
    """
    return _prepare_markers(run_dir)


def autologin_armed() -> tuple[bool, str]:
    """Whether the display manager is configured to log the GUI user in on boot.

    :func:`reboot` asks this before rebooting anything.  The resume unit is
    ``WantedBy=graphical-session.target``, so a reboot with no autologin puts the
    run behind a greeter nobody can answer: pytest never comes back, the run
    marker goes stale, and on that boot the recovery unit reads the stale marker
    as a crashed run and revokes the privileges and display-manager settings the
    run still believes it holds.  One reboot under those conditions cost a
    machine its whole run on 2026-12-11.

    The answer comes from the display manager's own configuration, read through
    the privileged helper - see :meth:`AutologinManager.armed` for why the
    harness's state manifest is not trusted for this.  A run that has no helper
    cannot answer the question and therefore does not reboot: in practice
    :file:`pytest.sh` has already refused to start such a run.
    """
    try:
        from .session import AutologinManager

        return AutologinManager().armed()
    except Exception as exc:
        return False, f"could not determine the autologin state: {exc}"


def _confirm_boot(previous_boot_id: str | None, seconds: float) -> bool:
    """Poll for a boot-ID change for up to *seconds*."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _current_boot_id() not in (None, previous_boot_id):
            return True
        time.sleep(1.0)
    return False


def _finish_shutdown(previous_boot_id: str | None) -> bool:
    """Wait out a shutdown systemd owns, and force only with a hard reset.

    Called the moment a request turns out to have been *accepted*: systemd is
    working through its units and the machine goes down shortly.  Issuing another
    reboot command now - especially the raw ``reboot(2)`` - lands in the middle of
    that and takes back over from systemd, which is the shape the stalled boots of
    2026-12-11/14 have: an abrupt syscall running the kernel's device shutdown
    while the orderly sequence the test asked for was half-done, on a machine whose
    GPU mode had just been changed.  So nothing is issued here.  If the machine
    still has not restarted after :data:`SHUTDOWN_WAIT_SECS`, the shutdown has
    stalled, and SysRq ``b`` is the one remaining lever that cannot collide with a
    device shutdown because it skips that stage outright.
    """
    print("  shutdown is in progress; waiting it out instead of issuing another reboot", flush=True)
    if _confirm_boot(previous_boot_id, SHUTDOWN_WAIT_SECS):
        return True
    print(f"  shutdown was scheduled but the machine never restarted after "
          f"{SHUTDOWN_WAIT_SECS:.0f}s; forcing a hard reset via SysRq", flush=True)
    priv_sysrq("1")
    priv_sysrq("b")
    if _confirm_boot(previous_boot_id, FORCE_CONFIRM_SECS):
        return True
    print("  WARNING: a reboot was requested and the machine did not restart; it probably "
          "stalled in the kernel's device shutdown and needs a power cycle", flush=True)
    return False


def reboot(run_dir: Path | None = None, graceful: bool = False, *, require_session: bool = True) -> bool:
    """Reboot the system.

    Never returns normally if a reboot command succeeds — the kernel kills
    the process.  Returns only when every method failed.

    ``graceful=True`` asks for a normal systemd shutdown and nothing else: use it
    when the test outcome depends on services receiving a proper shutdown
    sequence (e.g. brightness preservation).  Otherwise the ladder in
    :func:`reboot_chain` is walked, orderly requests first.

    Each request gets the confirmation window its kind deserves, and a shutdown
    systemd has already taken over is waited out instead of being escalated into
    - see :func:`shutdown_in_flight`.

    ``require_session=True`` (the default) refuses to reboot at all unless the
    display manager is armed to log the GUI user back in, which is what lets a
    run continue afterwards.  Pass ``require_session=False`` for a reboot that
    is *meant* to end the run - the teardown reboot after autologin has been
    restored, for example.

    Returns ``True`` only when a boot-ID change confirmed the reboot; returns
    ``False`` when every method failed and we are still on the same boot.
    """
    if require_session:
        armed, why = autologin_armed()
        if not armed:
            print(f"  REFUSING to reboot: {why}", flush=True)
            print(
                "  Rebooting here would end the run at a greeter it cannot get past, and the"
                " boot-time recovery unit would then tear down a run that is merely parked."
                " Fix the setup (start ./pytest.sh where sudo can prompt once), or pass"
                " require_session=False for a reboot that is meant to end the run.",
                flush=True,
            )
            return False

    state = _prepare_markers(run_dir)
    previous_boot_id = state["boot_id_before"]

    if graceful:
        for cmd in GRACEFUL_REBOOT_CMDS:
            print(f"  Trying graceful reboot: {' '.join(cmd)}", flush=True)
            result = _run(cmd)
            stderr = (result.stderr.strip() if result else "")
            print(f"    rc={result.returncode if result else None} stderr={stderr!r}", flush=True)
            accepted = result is not None and result.returncode == 0
            window = ORDERLY_CONFIRM_SECS if (accepted and is_orderly_request(cmd)) else FORCE_CONFIRM_SECS
            if _confirm_boot(previous_boot_id, window):
                return True
            if shutdown_in_flight():
                return _finish_shutdown(previous_boot_id)
            print("  Reboot not confirmed; trying next method...", flush=True)
        print("  No graceful method confirmed; falling back to other methods", flush=True)

    for cmd in reboot_chain():
        print(f"  Trying reboot ({reboot_method()} first): {' '.join(cmd)}", flush=True)
        result = _run(cmd)
        stderr = (result.stderr.strip() if result else "")
        print(f"    rc={result.returncode if result else None} stderr={stderr!r}", flush=True)
        orderly = is_orderly_request(cmd) and result is not None and result.returncode == 0
        window = ORDERLY_CONFIRM_SECS if orderly else FORCE_CONFIRM_SECS
        print(f"  Waiting {window:.0f}s for the reboot to take "
              f"({'orderly' if orderly else 'abrupt'} request)", flush=True)
        if _confirm_boot(previous_boot_id, window):
            return True
        if shutdown_in_flight():
            return _finish_shutdown(previous_boot_id)
        print("  Reboot not confirmed; trying next method...", flush=True)

    # Pre-flight: enable SysRq so the last-resort method works, and flush state
    # to disk before an abrupt reboot.
    priv_sysrq("1")
    _run(["sync"], timeout=10)
    print("  Rebooting via kernel reboot(2) syscall (privileged helper)...", flush=True)
    result = _run(["sudo", "-n", str(HELPER_PATH), "reboot"])
    stderr = (result.stderr.strip() if result else "")
    print(f"    rc={result.returncode if result else None} stderr={stderr!r}", flush=True)

    if _confirm_boot(previous_boot_id, FORCE_CONFIRM_SECS):
        return True
    if shutdown_in_flight():
        return _finish_shutdown(previous_boot_id)

    if _current_boot_id() == previous_boot_id:
        # Still here, nothing scheduled → the syscall did not take.  Ask systemd for
        # an orderly reboot as root before resorting to SysRq.
        print("  Reboot not confirmed; trying orderly reboot as root...", flush=True)
        result = _run(["sudo", "-n", str(HELPER_PATH), "reboot-graceful"])
        print(f"    rc={result.returncode if result else None} stderr={(result.stderr.strip() if result else '')!r}", flush=True)
        if _confirm_boot(previous_boot_id, ORDERLY_CONFIRM_SECS):
            return True
        if shutdown_in_flight():
            return _finish_shutdown(previous_boot_id)
        print("  Reboot not confirmed; forcing via SysRq...", flush=True)
        priv_sysrq("b")
        if _confirm_boot(previous_boot_id, FORCE_CONFIRM_SECS):
            return True
    # If SysRq b worked we never get here; reaching the end means the boot ID
    # never changed, so honestly report that the machine did not reboot.
    print("  WARNING: every reboot method failed; the system did NOT reboot", flush=True)
    return False


def reboot_requested_this_boot(run_dir: Path | None = None) -> bool:
    """Whether this boot asked for a reboot that has not happened yet.

    :file:`pytest.sh` has to know this before it tears down its own setup.  When
    a run asks for a reboot, systemd stops the script that asked for it, its EXIT
    trap runs, and the trap dismantles exactly what the next boot needs to carry
    on - autologin and the resume unit: the first reboot of the run of
    2026-12-11 printed "autologin restored: True; resume unit removed: True"
    while the machine was going down, so nothing could come back.

    A marker naming the *current* boot means the reboot is still pending: the
    markers are deleted once a new boot has been confirmed, which is what makes
    this distinguishable from a reboot that already happened.
    """
    current = _current_boot_id()
    if not current:
        return False
    paths = [EPHEMERAL_MARKER, _boot_id_state_path()]
    if run_dir is not None:
        paths.append(Path(run_dir) / "reboot-marker")
    for path in paths:
        try:
            if path.read_text(encoding="utf-8").strip() == current:
                return True
        except (OSError, ValueError):
            continue
    return False


def wait_for_boot(run_dir: Path | None = None, timeout: float = 600.0) -> bool:
    """Wait for the system to come back *from a different boot*.

    Returns ``True`` only when the new boot is confirmed — either the current
    boot ID differs from the one recorded by :func:`reboot` (read from the
    persistent marker or the ``boot-id`` state file), or the legacy marker
    signature holds (persistent marker present, ephemeral /tmp marker gone).

    If the system is up but the boot cannot be confirmed, returns ``False``
    with a loud warning instead of credulously declaring success: callers
    gate post-reboot verification on this, and a machine that never rebooted
    must not get to "verify" its way to a passing transition test.
    """
    print("Waiting for system to reboot...", flush=True)
    time.sleep(5)
    deadline = time.time() + timeout
    elapsed = 0
    persistent_prefix = Path(run_dir) / "reboot-marker" if run_dir is not None else None

    # Boot ID recorded before the reboot, from whichever source is available.
    boot_id_before = None
    for source in (persistent_prefix, _boot_id_state_path()):
        try:
            if source is not None and source.exists():
                value = source.read_text(encoding="utf-8").strip()
                if value and value != "reboot_pending":
                    boot_id_before = value
                    break
        except Exception:
            pass

    while time.time() < deadline:
        # Primary confirmation: the boot ID changed.
        rebooted = boot_id_before is not None and _current_boot_id() not in (None, boot_id_before)
        # Legacy confirmation: persistent marker survived, ephemeral did not.
        if not rebooted:
            p_exists = persistent_prefix is not None and persistent_prefix.exists()
            e_exists = Path(EPHEMERAL_MARKER).exists()
            if p_exists and not e_exists:
                rebooted = True
        if rebooted:
            print("  Reboot confirmed", flush=True)

        try:
            result = _run(["systemctl", "is-system-running"], timeout=10)
            status = (result.stdout.strip() if result else "")
            rc = result.returncode if result else None
            if status in ("running", "degraded") or (rc == 0 and status):
                if not rebooted:
                    print(
                        "  ERROR: system is up but on the SAME boot as before — "
                        "the reboot never happened",
                        flush=True,
                    )
                    return False
                print(f"  System rebooted and is {status} (after {elapsed}s)", flush=True)
                # Settle: give the system time to fully initialize.
                print("  Settling for 10s...", flush=True)
                time.sleep(10)
                for m in (persistent_prefix, EPHEMERAL_MARKER):
                    try:
                        if m is not None and Path(m).exists():
                            Path(m).unlink()
                    except Exception:
                        pass
                return True
            if status:
                print(f"  ... {status} ({elapsed}s)", flush=True, end="\r")
        except Exception:
            pass
        time.sleep(5)
        elapsed += 5
    print(f"  Timed out after {timeout}s", flush=True)
    return False


def did_reboot(run_dir: Path | None = None) -> bool:
    """Check whether a reboot occurred since the last :func:`reboot` call."""
    persistent = Path(run_dir) / "reboot-marker" if run_dir is not None else None
    if persistent is not None and persistent.exists() and not Path(EPHEMERAL_MARKER).exists():
        return True
    # Boot-ID based confirmation works even without a run directory.
    try:
        path = _boot_id_state_path()
        if path.exists():
            before = path.read_text(encoding="utf-8").strip()
            current = _current_boot_id()
            if before and current and before != current:
                return True
    except Exception:
        pass
    return False
