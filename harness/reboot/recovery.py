"""Run marker and boot-time recovery for reboot-aware runs.

A reboot kills pytest, so the harness must leave the machine in a state that can
be undone *later* — autologin on, a passwordless sudo rule, a resume unit.  Trust
ing the pytest process to undo it is not enough: that process is the thing the
reboot kills, and it can also die to Ctrl-C or a crash.  A leaked autologin
plus resume unit is exactly the state that makes a throwaway test install stop
being a usable test install.

Two pieces make the machine converge back on its own:

1. A per-user **run marker** (this module) written next to the other per-user
   harness state.  It is refreshed on every boot of a multi-boot run, so a live
   run is always recognisable — and writing it needs no privilege at all.
2. A root-owned **recovery unit** installed by ``pytest.sh`` that runs at every
   boot: if no marker is fresh, it revokes the sudoers rule, restores the
   display-manager configuration, deletes resume units, and disables itself.

The unit stays enabled after a clean run precisely so that the next boot
verifies the machine is clean; ``pytest.sh`` re-enables it for each new run.
:func:`build_recover_script` and :func:`build_recover_unit` are the single
source of truth for what gets installed, and they are pure text so they can be
generated and syntax-checked without root.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

__all__ = [
    "DEFAULT_MAX_RUN_AGE_MIN",
    "DEFAULT_RESUME_GRACE_SEC",
    "KEEP_SETUP_FLAG",
    "RECOVER_SCRIPT_PATH",
    "RECOVER_UNIT_NAME",
    "RECOVER_UNIT_PATH",
    "RESUME_GAVE_UP_NAME",
    "RUN_ACTIVE_NAME",
    "build_recover_script",
    "build_recover_unit",
    "clear_run_active",
    "current_boot_id",
    "mark_run_active",
    "refuse_if_suite_running",
    "run_active_age_seconds",
    "run_active_payload",
    "state_dir",
    "suite_is_running",
]

#: How long a run marker stays believable on elapsed time alone.  The marker is
#: refreshed on every boot of a multi-boot run, so this only needs to outlast a
#: deliberate pause; the boot-id check below is what decides quickly whether the
#: run is still alive *on this boot*.
DEFAULT_MAX_RUN_AGE_MIN = 90

#: How long recovery waits after boot before deciding that a marker left by an
#: earlier boot belongs to a run that is gone.  Autologin plus the resume unit
#: normally restamps the marker within seconds of the session starting; the
#: grace window only has to cover a slow desktop.
DEFAULT_RESUME_GRACE_SEC = 360

RUN_ACTIVE_NAME = "run-active"
RESUME_GAVE_UP_NAME = "GAVE_UP"

#: Touch this to tell the boot-time recovery to leave everything alone (useful
#: while hand-debugging a run that is waiting to be resumed).
KEEP_SETUP_FLAG = Path("/var/lib/gui-testing/keep-setup")

RECOVER_UNIT_NAME = "gui-testing-recover.service"
RECOVER_UNIT_PATH = Path("/etc/systemd/system") / RECOVER_UNIT_NAME
RECOVER_SCRIPT_PATH = Path("/usr/local/libexec") / "gui-testing-recover"


def state_dir() -> Path:
    """Per-user harness state (same directory the idle/graphics state uses)."""
    return Path.home() / ".local" / "share" / "gui-testing"


def run_active_path() -> Path:
    return state_dir() / RUN_ACTIVE_NAME


def current_boot_id() -> str | None:
    """The kernel boot id for *this* boot, or ``None`` if it cannot be read.

    Recovery uses it to tell a run that is still alive on this boot from a
    marker that a dead run left behind: only a live process running now can
    stamp the current id, and a hard freeze or power cut leaves the old one.
    """
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _durable_write(path: Path, text: str) -> None:
    """Atomically write *text* with fsyncs (stdlib-only local copy).

    The run marker is the only thing standing between a mid-run reboot and
    the recovery unit tearing down a live run's setup; losing it to a crash
    or power cut would abort the run.  Kept local so this module stays
    importable without the artifacts package (the recovery path must work
    in minimal environments).
    """
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def mark_run_active(run_dir: Path | str, *, note: str | None = None) -> bool:
    """Write/refresh the marker that tells recovery a run is in progress."""
    payload = {
        "run_dir": str(run_dir),
        "updated_epoch": int(time.time()),
        "pid": os.getpid(),
        "boot_id": current_boot_id(),
    }
    if note:
        payload["note"] = note
    try:
        directory = state_dir()
        directory.mkdir(parents=True, exist_ok=True)
        _durable_write(run_active_path(), json.dumps(payload, indent=2) + "\n")
        return True
    except OSError:
        return False


def clear_run_active() -> bool:
    try:
        run_active_path().unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def run_active_age_seconds() -> float | None:
    """Seconds since the marker was refreshed, or ``None`` if there is none."""
    try:
        return max(0.0, time.time() - run_active_path().stat().st_mtime)
    except OSError:
        return None


def run_active_payload() -> dict | None:
    """The run marker's contents, or ``None`` when there is none or it is unreadable."""
    try:
        return json.loads(run_active_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _process_state(pid: int) -> str | None:
    """The kernel's one-letter state of `pid`, or ``None`` if there is no such process.

    Parsed after the **last** `)` because field 1 is the executable's name in parentheses and
    may itself contain spaces and parentheses; the state follows it.
    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    close = stat.rfind(")")
    if close == -1:
        return None
    state = stat[close + 1:].split()
    return state[0] if state else None


def _process_is_live(pid: int) -> bool:
    """True when `pid` names a process that can still do work.

    A **zombie** does not: it has exited and is only waiting to be reaped, yet its
    `/proc/<pid>` entry - and its command line - are still there.  A liveness test written
    as "`/proc/<pid>` exists" therefore reads a defunct run as a live one, which is what
    happened on 10.17.90.120 on 2026-12-25, where an hour-old replayed run kept refusing
    to let the box be armed after it had written its own report.
    """
    state = _process_state(pid)
    if state is None:
        # No /proc/<pid>/stat: either no such process, or a procfs that will not say.
        # Fall back to the directory, so a restricted procfs cannot block a run.
        return Path(f"/proc/{pid}").exists()
    return state not in ("Z", "X")


def suite_is_running(*, max_age_min: int = DEFAULT_MAX_RUN_AGE_MIN) -> dict | None:
    """The marker of a run that is in progress *now*, or ``None``.

    "Now" is the definition the boot-time recovery already uses to decide not to tear a
    run down: stamped with this boot's id and refreshed within `max_age_min`.  A marker
    left by a dead run, or one that has not been re-stamped since a reboot, does not
    count, so this never blocks a first run on a fresh boot.

    The recorded **pid** also has to exist.  Without it, a run that is killed or dies
    without clearing its marker leaves a guard refusing for the whole age window - a
    minute for a marker that was refreshed moments ago, up to ninety for one that kept
    being re-stamped.  PID reuse is covered by the boot-id and age checks around it: a
    process that inherits a dead run's pid on the same boot, inside that window, is a
    far smaller risk than believing every marker a crash leaves behind.

    Standalone click-driving tools ask this before touching the pointer.  Driving the
    pointer and switching profiles while a suite runs corrupts that suite's verdicts,
    and there is no other way to notice afterwards: on 10.17.91.235 on 2026-12-25 an
    ad-hoc row sweep overlapped a full-suite run on the same box, and the run - which
    reported a normal-looking verdict table - had to be thrown away because a second
    driver was clicking the same tray and setting profiles underneath it.
    """
    payload = run_active_payload()
    if not payload:
        return None
    boot = current_boot_id()
    if boot and payload.get("boot_id") != boot:
        return None
    updated = payload.get("updated_epoch")
    if isinstance(updated, int) and time.time() - updated > max_age_min * 60:
        return None
    pid = payload.get("pid")
    if isinstance(pid, int) and not _process_is_live(pid):
        return None
    return payload


def refuse_if_suite_running(what: str, allow: bool = False) -> None:
    """Stop a click-driving tool from running on top of a suite on the same box.

    Not a formality: on 2026-12-25 a manual `scripts/measure_menu_rows.py` sweep was
    launched against 10.17.91.235 while `./pytest.sh system76-power` was running there.
    Both drove the same pointer, the sweep switched profiles while the suite was reading
    them, and the suite's verdict table came out looking perfectly normal - the only
    honest remedy was to throw the run away.  A probe has no other way to notice, so it
    asks for the run marker, which is how a live run says it is busy.

    Raises ``SystemExit`` unless `allow`, in which case it only warns.
    """
    marker = suite_is_running()
    if not marker:
        return
    age = int(time.time() - int(marker.get("updated_epoch") or 0))
    message = (f"{what}: refusing to drive the pointer - a test run is in progress on this box "
               f"({marker.get('run_dir')}, pid {marker.get('pid')}, marker refreshed {age}s ago). "
               f"A second driver clicking and switching profiles underneath it corrupts that run's "
               f"verdicts.  Wait for it to finish, or pass --allow-concurrent if you are sure the run "
               f"is dead (its marker is stamped with boot id {marker.get('boot_id')}).")
    if allow:
        print(f"WARNING: {message}", flush=True)
        return
    raise SystemExit(message)
    """Stop a click-driving tool from running on top of a suite on the same box.

    Not a formality: on 2026-12-25 a manual `scripts/measure_menu_rows.py` sweep was
    launched against 10.17.91.235 while `./pytest.sh system76-power` was running there.
    Both drove the same pointer, the sweep switched profiles while the suite was reading
    them, and the suite's verdict table came out looking perfectly normal - the only
    honest remedy was to throw the run away.  A probe has no other way to notice, so it
    asks for the run marker, which is how a live run says it is busy.

    Raises ``SystemExit`` unless `allow`, in which case it only warns.
    """
    marker = suite_is_running()
    if not marker:
        return
    age = int(time.time() - int(marker.get("updated_epoch") or 0))
    message = (f"{what}: refusing to drive the pointer - a test run is in progress on this box "
               f"({marker.get('run_dir')}, pid {marker.get('pid')}, marker refreshed {age}s ago). "
               f"A second driver clicking and switching profiles underneath it corrupts that run's "
               f"verdicts.  Wait for it to finish, or pass --allow-concurrent if you are sure the run "
               f"is dead (its marker is stamped with boot id {marker.get('boot_id')}).")
    if allow:
        print(f"WARNING: {message}", flush=True)
        return
    raise SystemExit(message)


def build_recover_script(
    *,
    max_age_min: int = DEFAULT_MAX_RUN_AGE_MIN,
    resume_grace_sec: int = DEFAULT_RESUME_GRACE_SEC,
) -> str:
    """POSIX shell body for the boot-time recovery unit."""
    return f"""#!/bin/sh
# Installed by pytest.sh - do not edit, regenerated on every run.
# Brings the machine back to a clean, testable state when no test run is in
# progress: revokes the passwordless sudo rule, restores the display-manager
# configuration, and deletes resume units.  Runs at every boot, then disables
# itself; pytest.sh re-enables it whenever a run starts.
set -u

MAX_AGE_MIN="${{GUI_TESTING_RECOVER_MAX_AGE_MIN:-{max_age_min}}}"
GRACE_SEC="${{GUI_TESTING_RECOVER_GRACE_SEC:-{resume_grace_sec}}}"
SUDOERS=/etc/sudoers.d/gui-testing
HELPER=/usr/local/libexec/gui-testing-privileged
KEEP_SETUP={KEEP_SETUP_FLAG}
RECHECK="${{GUI_TESTING_RECOVER_RECHECK:-0}}"

if [ -e "$KEEP_SETUP" ]; then
    # Someone asked for this (see harness/reboot/helper.py: cmd_keep_setup), so do
    # not undo it.  Say whether a run is actually using that grant, because the
    # combination of "flag present" and "no marker" is a machine left with a
    # passwordless root grant and nothing running.
    HELD_FOR=""
    for marker in /home/*/.local/share/gui-testing/{RUN_ACTIVE_NAME} /root/.local/share/gui-testing/{RUN_ACTIVE_NAME}; do
        [ -f "$marker" ] && HELD_FOR="run marker present"
    done
    echo "gui-testing-recover: $KEEP_SETUP present; leaving the grant, autologin and resume units in place (${{HELD_FOR:-no run marker}})"
    if [ -z "$HELD_FOR" ] && [ -e "$SUDOERS" ]; then
        echo "gui-testing-recover: no run is using that grant. Clear it with:"
        echo "  sudo $HELPER keep-setup off && sudo $HELPER recover"
    fi
    exit 0
fi

# Is a run actually alive *right now*?  Every boot of a multi-boot run restamps
# the marker with the kernel boot id, so a marker carrying this boot's id can
# only have come from a live process.  A marker from an earlier boot is
# ambiguous in exactly one way: the run may have been rebooted and not resumed
# yet, or it may have died (freeze, power cut, killed resume unit).  Elapsed
# time alone cannot tell those apart, so re-run this check once after a grace
# window: if nothing stamped this boot by then, the run is gone.
BOOT_ID="$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo "")"
SEEN=0
LIVE=0
GONE=0
REARMED=0
marker=""
for marker in /home/*/.local/share/gui-testing/{RUN_ACTIVE_NAME} /root/.local/share/gui-testing/{RUN_ACTIVE_NAME}; do
    [ -f "$marker" ] || continue
    SEEN=1
    marker_boot="$(sed -n 's/.*"boot_id"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' "$marker" 2>/dev/null | head -1)"
    if [ -n "$BOOT_ID" ] && [ -n "$marker_boot" ] && [ "$marker_boot" = "$BOOT_ID" ]; then
        LIVE=1
        echo "gui-testing-recover: run is live on this boot ($marker); leaving setup in place"
        break
    fi
    if [ -z "$(find "$marker" -mmin "-$MAX_AGE_MIN" 2>/dev/null)" ]; then
        GONE=1
        echo "gui-testing-recover: marker older than $MAX_AGE_MIN min ($marker); run is gone"
        break
    fi
    if [ "$RECHECK" = "1" ]; then
        GONE=1
        echo "gui-testing-recover: marker from an earlier boot never refreshed on this boot ($marker); run is gone"
        break
    fi
    if [ "$REARMED" = "0" ] && command -v systemd-run >/dev/null 2>&1; then
        systemd-run --quiet --collect --property=Type=oneshot \\
            --description="gui-testing recovery recheck" \\
            --setenv=GUI_TESTING_RECOVER_RECHECK=1 \\
            --on-active="$GRACE_SEC" "$0" >/dev/null 2>&1 && REARMED=1
    fi
done

if [ "$LIVE" = "1" ]; then
    exit 0
fi
if [ "$SEEN" = "0" ]; then
    echo "gui-testing-recover: no run marker at all; nothing to protect"
elif [ "$GONE" = "0" ]; then
    if [ "$REARMED" = "1" ]; then
        echo "gui-testing-recover: run may still resume; rechecking in $GRACE_SEC s"
    else
        echo "gui-testing-recover: could not schedule a recheck; leaving setup in place this boot"
    fi
    exit 0
fi

echo "gui-testing-recover: no live run on this boot; restoring machine state"

# Say why the run ended, in the bundle it left behind.  A run whose machine never
# came back from a reboot has no report at all: the pytest session that writes the
# report never started, and after a power cycle the recovery path above takes the
# setup down before anything can resume.  What is left is then a directory of
# artifacts that simply stops mid-item, with nothing naming the reason.  This boot
# is the first chance to record anything, so record the least that explains it.
if [ -n "$marker" ] && [ -f "$marker" ]; then
    RUN_DIR="$(sed -n 's/.*"run_dir"[[:space:]]*:[[:space:]]*"\\([^"]*\\)".*/\\1/p' "$marker" 2>/dev/null | head -1)"
    ALIVE_EPOCH="$(sed -n 's/.*"updated_epoch"[[:space:]]*:[[:space:]]*\\([0-9]\\+\\).*/\\1/p' "$marker" 2>/dev/null | head -1)"
    if [ -n "$RUN_DIR" ] && [ -d "$RUN_DIR" ]; then
        NOTE="$RUN_DIR/ABORTED-no-live-run.txt"
        echo "This run ended at the boot-time recovery, not at the end of its tests." > "$NOTE" 2>/dev/null
        if [ -s "$NOTE" ]; then
            echo "" >> "$NOTE"
            echo "The recovery unit found no run alive on this boot and restored the" >> "$NOTE"
            echo "machine's display manager, sudoers grant and resume units, so nothing" >> "$NOTE"
            echo "resumed the pytest session.  If the machine was switched off, frozen, or" >> "$NOTE"
            echo "otherwise unreachable when this ran, it never came back from the reboot" >> "$NOTE"
            echo "its own test asked for and needed a power cycle." >> "$NOTE"
            echo "" >> "$NOTE"
            echo "boot_id:            $BOOT_ID" >> "$NOTE"
            echo "recorded at:        $(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$NOTE"
            echo "run marker:         $marker" >> "$NOTE"
            echo "marker payload:     $(tr -d '\\n' < "$marker" 2>/dev/null)" >> "$NOTE"
            # How long the machine was actually out of the picture.  The marker
            # carries the epoch of the last refresh a live run made, so the
            # distance from that to this boot is the silence - stated, rather
            # than left for a reader to subtract from two timestamps.  On
            # 2026-12-11 a COSMIC machine asked for a reboot at 15:34:48 and did
            # not boot again until Dec 14 09:59; nothing in the bundle said so.
            if [ -n "$ALIVE_EPOCH" ]; then
                echo "run last alive at:  $(date -u -d "@$ALIVE_EPOCH" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo "epoch $ALIVE_EPOCH")" >> "$NOTE"
                echo "silent for:         $(( ( $(date +%s) - ALIVE_EPOCH ) / 60 )) minutes (marker refresh to this boot)" >> "$NOTE"
            fi
            # Did the previous boot leave anything logged about why it stopped?  A
            # panic writes a pstore record that survives it, and systemd-pstore
            # moves that record out of /sys/fs/pstore into /var/lib/systemd/pstore
            # on the next boot, so look in both.  Empty in both places says nothing
            # panicked: the machine hung with no diagnostic, which is what happened
            # to the COSMIC box on 2026-12-11 (3984 minutes) and again on Dec 14
            # (103 minutes) - both times inside the reboot its own test asked for,
            # on the abrupt reboot(2) path, on a machine booted `loglevel=0` with
            # every panic-on-lockup sysctl at its default of 0.  A run that armed
            # the kernel guard and used the current helper arms the blocked-task
            # panic itself a moment before asking for any reboot, so on such a box
            # an empty pstore means the stall was not a wedged task, not that
            # nothing happened.
            PSTORE="$(ls /sys/fs/pstore 2>/dev/null | tr '\\n' ' ')"
            PSTORE_SAVED="$(ls /var/lib/systemd/pstore 2>/dev/null | tr '\\n' ' ')"
            echo "pstore:             ${{PSTORE:-(empty)}}" >> "$NOTE"
            echo "pstore saved:       ${{PSTORE_SAVED:-(empty)}}" >> "$NOTE"
            # The machine's own last words.  This unit runs as root, so it can read
            # the previous boot's journal that the run's own user cannot: whether
            # the boot that ended reached systemd's shutdown sequence at all is the
            # difference between "the kernel stalled bringing itself down" and
            # "something else froze first", and it used to take an SSH session and
            # an hour to find out.
            echo "" >> "$NOTE"
            echo "--- last 15 records of the boot that ended, from the journal ---" >> "$NOTE"
            journalctl -b -1 --no-pager -o short-precise -n 15 >> "$NOTE" 2>&1 || echo "journalctl could not read the previous boot" >> "$NOTE"
            echo "--- last 10 kernel records of that boot ---" >> "$NOTE"
            journalctl -b -1 --no-pager -k -o short-precise -n 10 >> "$NOTE" 2>&1 || true
            echo "" >> "$NOTE"
            echo 'The last item and its phase are in manifest.json (a status of unknown' >> "$NOTE"
            echo "means it was mid-flight); resume/completed.json lists what had finished." >> "$NOTE"
            echo 'A resumed run also writes resume/previous-boot.txt with the same journal' >> "$NOTE"
            echo "views, and resume/outage.txt with how long the machine was silent." >> "$NOTE"
        else
            echo "gui-testing-recover: could not write a note in $RUN_DIR"
        fi
    fi
fi

# Revoke passwordless root first, so nothing can use a stale grant.
if [ -e "$SUDOERS" ]; then
    rm -f "$SUDOERS"
    echo "gui-testing-recover: removed $SUDOERS"
fi

# Preferred path: the root-owned helper knows how to restore each desktop's
# autologin configuration, disarm the run's kernel guard and linger flags, and
# clear its own state.
if [ -x "$HELPER" ]; then
    "$HELPER" recover || echo "gui-testing-recover: helper recover reported a problem" >&2
else
    echo "gui-testing-recover: helper missing; if a run armed the panic-on-Oops" \\
         "guard it may still be set (see /var/lib/gui-testing/kernel-guard.json)" >&2
fi

# Fallback for when the helper (or its snapshot) is gone: delete what the
# harness created, including the systemd unit and its enable symlink (the
# symlink is checked separately because it can dangle after the unit file is
# already gone).
for unit in /home/*/.config/systemd/user/gui-testing-resume.service /root/.config/systemd/user/gui-testing-resume.service; do
    [ -e "$unit" ] || continue
    rm -f "$unit"
    rm -f "$(dirname "$unit")/graphical-session.target.wants/gui-testing-resume.service"
    echo "gui-testing-recover: removed $unit"
done
for link in /home/*/.config/systemd/user/graphical-session.target.wants/gui-testing-resume.service /root/.config/systemd/user/graphical-session.target.wants/gui-testing-resume.service; do
    [ -L "$link" ] || continue
    rm -f "$link"
    echo "gui-testing-recover: removed dangling $link"
done
for marker in /home/*/.local/share/gui-testing/{RUN_ACTIVE_NAME} /root/.local/share/gui-testing/{RUN_ACTIVE_NAME}; do
    [ -f "$marker" ] && rm -f "$marker"
done

# Clean for this boot; the next ./pytest.sh re-arms us.
systemctl disable {RECOVER_UNIT_NAME} >/dev/null 2>&1 || true
echo "gui-testing-recover: done"
exit 0
"""


def build_recover_unit(
    *,
    max_age_min: int = DEFAULT_MAX_RUN_AGE_MIN,
    resume_grace_sec: int = DEFAULT_RESUME_GRACE_SEC,
) -> str:
    """systemd unit that runs :func:`build_recover_script` at every boot."""
    return f"""[Unit]
Description=Undo GUI test harness leftovers when no run is active
After=multi-user.target

[Service]
Type=oneshot
Environment="GUI_TESTING_RECOVER_MAX_AGE_MIN={max_age_min}"
Environment="GUI_TESTING_RECOVER_GRACE_SEC={resume_grace_sec}"
ExecStart={RECOVER_SCRIPT_PATH}

[Install]
WantedBy=multi-user.target
"""
