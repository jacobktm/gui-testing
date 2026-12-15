"""Privileged primitives for reboot-aware runs.

``pytest.sh`` installs a deliberately narrow sudoers rule that whitelists
exactly one command: the root-owned wrapper script at :data:`HELPER_PATH`.  That
wrapper ``cd``s to a root-owned snapshot of this package and execs the package's
reboot CLI, so the passwordless-sudo grant can never be steered toward
user-writable code.

Why not grant ``python3 -m harness.reboot <subcmd>`` directly?  ``sudo`` keeps
the caller's working directory and ``python3 -m`` puts that directory on
``sys.path``, so ``cd /tmp/evil && sudo -n python3 -m harness.reboot status``
would execute attacker-controlled Python as root.  Likewise, granting ``tee``,
``cat`` or ``rm`` gives root-level writes/deletes to whichever paths appear in
the rule.  Both shapes are replaced here by one fixed command whose behaviour is
decided by root-owned code.

Two roles:

* client side, running as the test user: :func:`priv_read`, :func:`priv_write`,
  :func:`priv_remove`, :func:`priv_sysrq`, :func:`priv_reboot`,
  :func:`priv_reboot_graceful`, :func:`priv_boot_log`, :func:`priv_cleanup`
* server side, running as root when the wrapper executes the CLI:
  :func:`dispatch` and its :func:`cmd_*` handlers

Every target path is hard-coded or allowlisted here, on purpose: the caller must
not be able to choose an arbitrary file.  The sudoers file itself is only ever
*removed* (see :func:`cmd_cleanup`), never written, so a compromised run cannot
widen its own grant.  The journal reads offered by :func:`cmd_boot_log` are the
same shape on purpose: a name picks one of a few fixed command lines, and no
caller-supplied text ever reaches argv.

Standard library only: the wrapper runs the system interpreter, not the project
virtualenv.
"""

from __future__ import annotations

import ctypes
import json
import os
import pwd
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

__all__ = [
    "COSMIC_GREETER_CONFIG",
    "DM_UNITS",
    "GDM_CONFIGS",
    "GREETD_CONFIG",
    "HELPER_PATH",
    "KEEP_SETUP_FLAG",
    "KERNEL_GUARD_STATE",
    "KERNEL_GUARD_SYSCTLS",
    "LIGHTDM_CONFIG",
    "LINGER_MARKER_DIR",
    "SDDM_CONFIG",
    "SERVER_ACTIONS",
    "SNAPSHOT_DIR",
    "STATE_DIR",
    "SUDOERS_FILE",
    "UNIT_FILE_NAME",
    "dispatch",
    "helper_available",
    "linger_enabled",
    "linger_status",
    "priv_cleanup_sudoers",
    "priv_cleanup_unit",
    "priv_boot_log",
    "priv_dm",
    "priv_kernel_guard",
    "priv_read",
    "priv_reboot",
    "priv_reboot_graceful",
    "priv_remove",
    "priv_sysrq",
    "priv_write",
]

# Root-owned wrapper whitelisted in sudoers.  Overridable for unusual installs
# and for tests; ``pytest.sh`` exports this to the whole run.
HELPER_PATH = Path(
    os.environ.get("GUI_TESTING_PRIVILEGED_HELPER", "/usr/local/libexec/gui-testing-privileged")
)

# Root-owned copy of this package that the wrapper executes.
SNAPSHOT_DIR = Path(
    os.environ.get("GUI_TESTING_PRIVILEGED_SNAPSHOT", "/usr/local/libexec/gui-testing")
)

# Harness state directory (snapshots of display-manager configuration).
STATE_DIR = Path("/var/lib/gui-testing")

# The sudoers rule the harness installs.  Removable by ``cleanup`` only.
SUDOERS_FILE = Path("/etc/sudoers.d/gui-testing")

# Display-manager configurations the harness is allowed to edit.
COSMIC_GREETER_CONFIG = Path("/etc/greetd/cosmic-greeter.toml")
GREETD_CONFIG = Path("/etc/greetd/config.toml")
GDM_CONFIGS = (Path("/etc/gdm3/custom.conf"), Path("/etc/gdm/custom.conf"))
LIGHTDM_CONFIG = Path("/etc/lightdm/lightdm.conf")
SDDM_CONFIG = Path("/etc/sddm.conf.d/zz-gui-testing-autologin.conf")

# Name of the systemd user unit that resumes a run after a reboot.
UNIT_FILE_NAME = "gui-testing-resume.service"

# Exact paths that may be read, written or removed.  SUDOERS_FILE is excluded on
# purpose: the helper only ever deletes it.
EDITABLE_EXACT = (
    COSMIC_GREETER_CONFIG,
    GREETD_CONFIG,
    LIGHTDM_CONFIG,
    SDDM_CONFIG,
    *GDM_CONFIGS,
)

# SysRq entry points, keyed by the single character the harness writes.
SYSRQ_TARGETS = {
    "1": Path("/proc/sys/kernel/sysrq"),
    "b": Path("/proc/sysrq-trigger"),
}

# Subcommands handled here rather than by :mod:`harness.reboot.__main__`.
SERVER_ACTIONS = (
    "read", "write", "remove", "sysrq", "reboot", "reboot-graceful",
    "cleanup-unit", "dm", "kernel-guard", "linger", "keep-setup", "boot-log",
)

#: Display-manager service units, in the order the harness tries them.
DM_UNITS = ("gdm3", "gdm", "cosmic-greeter", "lightdm", "sddm")

#: Safety net for a driver Oops during a run.  An Oops on the GPU path leaves
#: the machine alive but frozen with interrupts disabled - nothing resumes, the
#: console is dead, and the run sits there until someone presses the power
#: button (seen on Pop!_OS 22.04, nvidia-open 595).  Panicking instead turns it
#: into a reboot the resume unit picks up in seconds.
#:
#: `softlockup_panic` only covers a loop that still takes the scheduler tick; a
#: machine stuck with interrupts off - which is what the paragraph above
#: describes, and what a hang inside the reboot path looks like - never ticks, so
#: only the hard lockup detector (NMI based) fires for it.  Measured on the
#: Pop!_OS 24.04/COSMIC box on 2026-12-14, after it failed to come back from a
#: transition reboot for 3984 minutes with an empty `/sys/fs/pstore`:
#: `kernel.hardlockup_panic = 0` and `kernel.nmi_watchdog = 0`, i.e. that detector
#: was off, so a stuck CPU stayed silent forever.
#:
#: Only armed while a run is live; :func:`cmd_kernel_guard` restores whatever
#: was in effect beforehand, and the boot-time recovery unit disarms it if the
#: run died without cleaning up.
KERNEL_GUARD_SYSCTLS = {
    "kernel.panic": "30",
    "kernel.panic_on_oops": "1",
    "kernel.softlockup_panic": "1",
    "kernel.hardlockup_panic": "1",
}

#: Tried but not required: some CPUs cannot turn the NMI watchdog on at runtime,
#: and losing hard-lockup detection is not a reason to refuse the rest of the
#: guard.  What happened is reported so a run log says which detectors were live.
KERNEL_GUARD_OPTIONAL_SYSCTLS = {
    "kernel.nmi_watchdog": "1",
}

#: Written by the reboot verbs themselves, seconds before the machine is asked to
#: restart, and never left behind - the box is going down either way, so unlike
#: :data:`KERNEL_GUARD_SYSCTLS` these need no snapshot and no disarm.
#:
#: Why they are worth writing at all: on 2026-12-11 and 2026-12-14 the COSMIC
#: machine was asked for eighteen raw ``reboot`` verbs and four of them never
#: brought the machine back - the panel stayed black for 9, 20, 103 and 3984
#: minutes until someone forced the power off.  Each of those boots ends the same
#: way in the journal: the sudo line naming this verb, and then nothing at all,
#: not one service-stop or kernel shutdown record.  Whatever stalled inside the
#: kernel's device shutdown, the machine's defaults made it invisible and
#: permanent - it boots ``quiet splash loglevel=0 systemd.show_status=false``, so
#: the panel shows nothing; ``kernel.hung_task_panic=0`` means a task wedged in
#: the shutdown path only prints a warning nobody is watching; and with
#: ``kernel.panic=0`` even a panic would sit there forever.  Arming these turns
#: the same stall into a panic that leaves an EFI pstore record and, when the run
#: also armed :data:`KERNEL_GUARD_SYSCTLS`, restarts by itself in 30 s.
REBOOT_STALL_SYSCTLS = {
    "kernel.hung_task_panic": "1",
    "kernel.printk": "7 4 1 7",
}

#: Fallback for boxes that ship the blocked-task detector switched off: a timeout
#: of 0 disables it, which would leave nothing to panic.
REBOOT_STALL_TASK_TIMEOUT = "120"

#: Seconds to sit at a panic screen before restarting, for the case where the run
#: never armed :data:`KERNEL_GUARD_SYSCTLS`.  Written only when the machine's own
#: value is the distro default of 0, which means "sit here forever".
REBOOT_STALL_PANIC_REBOOT = "30"

#: Saved pre-run sysctl values, so ``kernel-guard off`` puts them back.
KERNEL_GUARD_STATE = STATE_DIR / "kernel-guard.json"

#: Saved pre-run linger state per user, so ``linger off`` puts it back.
LINGER_STATE = STATE_DIR / "linger.json"


# ---------------------------------------------------------------------------
# Server side (runs as root)
# ---------------------------------------------------------------------------


class HelperPathError(ValueError):
    """Raised when a requested path is not on the helper's allowlist."""


def _resolved(path_text: str) -> Path:
    """Absolute, symlink-resolved path, rejecting anything indirection-prone."""
    candidate = Path(path_text)
    if not candidate.is_absolute():
        raise HelperPathError(f"refusing relative path: {path_text!r}")
    resolved = Path(os.path.realpath(str(candidate)))
    if resolved != Path(os.path.normpath(str(candidate))):
        raise HelperPathError(f"refusing path that resolves elsewhere: {path_text!r} -> {resolved}")
    return resolved


def _is_unit_file(path: Path) -> bool:
    parts = path.parts
    if path.name != UNIT_FILE_NAME:
        return False
    if parts[0] != "/" or len(parts) < 2 or parts[1] not in ("home", "root"):
        return False
    return ".config" in parts and "systemd" in parts and "user" in parts


def guard(path_text: str, *, remove: bool = False) -> Path:
    """Return the allowlisted absolute path for ``path_text``.

    Raises :class:`HelperPathError` for anything the helper is not permitted to
    touch.  ``remove`` additionally accepts resume-unit unit files and symlinks
    under a user's ``.config/systemd/user`` tree.
    """
    resolved = _resolved(path_text)
    if resolved in EDITABLE_EXACT:
        return resolved
    if resolved.parent == STATE_DIR and resolved.name not in ("", "."):
        return resolved
    if remove and _is_unit_file(resolved):
        return resolved
    raise HelperPathError(f"path is not on the helper allowlist: {resolved}")


def cmd_read(path_text: str) -> tuple[int, str]:
    try:
        return 0, guard(path_text).read_text(encoding="utf-8")
    except HelperPathError as exc:
        return 2, f"{exc}\n"
    except OSError:
        # Missing or unreadable: the caller treats empty output as "absent".
        return 1, ""


def cmd_write(path_text: str, text: str) -> tuple[int, str]:
    try:
        destination = guard(path_text)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Write-and-rename so a reboot landing mid-write cannot truncate state.
        tmp = destination.parent / f".{destination.name}.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.sync()
        tmp.replace(destination)
        os.sync()
        return 0, ""
    except HelperPathError as exc:
        return 2, f"{exc}\n"
    except OSError as exc:
        return 1, f"write failed: {exc}\n"


def cmd_remove(path_text: str) -> tuple[int, str]:
    try:
        target = guard(path_text, remove=True)
    except HelperPathError as exc:
        return 2, f"{exc}\n"
    try:
        target.unlink()
        return 0, ""
    except FileNotFoundError:
        return 0, ""
    except OSError as exc:
        return 1, f"remove failed: {exc}\n"


def cmd_cleanup_unit(path_text: str) -> tuple[int, str]:
    """Remove a resume unit *and* its ``.wants`` symlink in one allowlisted call."""
    rc, message = cmd_remove(path_text)
    unit = Path(path_text)
    if unit.parent.name == "user":
        wants = unit.parent / "graphical-session.target.wants" / unit.name
        try:
            wants.unlink()
        except (FileNotFoundError, OSError):
            pass
    return rc, message


def cmd_sysrq(value: str) -> tuple[int, str]:
    target = SYSRQ_TARGETS.get(value)
    if target is None:
        return 2, f"sysrq value must be one of {sorted(SYSRQ_TARGETS)}\n"
    try:
        target.write_text(value, encoding="utf-8")
        return 0, ""
    except OSError as exc:
        return 1, f"sysrq write to {target} failed: {exc}\n"


def _systemctl(args: Sequence[str], *, timeout: float = 30.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["systemctl", *args], capture_output=True, text=True, timeout=timeout, check=False,
    )


def _running_dm_unit() -> str | None:
    """Name of the display-manager service that is running, or ``None``."""
    try:
        result = _systemctl(
            ["list-units", "--type=service", "--state=running", "--plain", "--no-legend"],
        )
    except (OSError, subprocess.SubprocessError):
        return None
    known = set(DM_UNITS)
    for line in result.stdout.splitlines():
        unit = (line.split(None, 1) or [""])[0].strip()
        stem = unit[: -len(".service")] if unit.endswith(".service") else unit
        if stem in known:
            return unit
    return None


def _installed_dm_unit() -> str | None:
    """First display-manager unit installed on this system, running or not."""
    for candidate in DM_UNITS:
        try:
            result = _systemctl(["list-unit-files", f"{candidate}.service", "--plain", "--no-legend"])
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode == 0 and candidate in result.stdout:
            return f"{candidate}.service"
    return None


#: How long the display manager may stay stopped before the helper puts it back
#: by itself.  A run always brings the session back when its own work is done;
#: this covers the case where the run is killed while the session is down, which
#: otherwise leaves the machine with no GUI session and no process left that
#: intends to restore one.
DM_RESTORE_GUARD_SEC = 900

DM_RESTORE_GUARD_UNIT = "gui-testing-dm-restore"


def _arm_dm_restore_guard() -> str:
    """Arm a one-shot that starts the display manager if nothing else does.

    A transient *system* unit, so it belongs neither to the user manager nor to
    the session being taken down, and it is gone once it has fired.  The point is
    that a display manager stopped for a discrete-GPU power toggle must come back
    even if the process that stopped it does not.
    """
    command = [
        "systemd-run",
        f"--on-active={DM_RESTORE_GUARD_SEC}s",
        f"--unit={DM_RESTORE_GUARD_UNIT}",
        "--property=Type=oneshot",
        str(HELPER_PATH), "dm", "start",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"WARNING: display manager restore guard failed to arm: {exc}"
    detail = (result.stderr or result.stdout or "").strip()
    if result.returncode != 0 and "already exists" not in detail:
        return f"WARNING: display manager restore guard failed to arm: {detail}"
    return (
        f"display manager restore guard armed: {DM_RESTORE_GUARD_UNIT} will start "
        f"it in {DM_RESTORE_GUARD_SEC}s if it is still down"
    )


def cmd_dm(action: str) -> tuple[int, str]:
    """Stop or start the display manager.

    This exists for one reason: powering the discrete GPU off while the display
    server still holds it oopses the driver and freezes the machine with
    interrupts disabled (nvidia-open 595 on Pop!_OS 22.04: ``nv_drm_dev_unload``
    -> ``RevokeSubOwnership`` NULL deref, "Xorg exited with irqs disabled").  A
    graphics-power test has to take the session down first, and bring it back
    afterwards.  The unit is detected, never supplied by the caller.
    """
    if action not in ("stop", "start", "restart"):
        return 2, "dm expects stop|start|restart\n"
    unit = _running_dm_unit()
    if unit is None:
        if action == "stop":
            return 0, "no display manager running\n"
        unit = _installed_dm_unit()
    if unit is None:
        return 1, "no known display manager unit on this system\n"
    try:
        result = _systemctl([action, unit], timeout=120.0)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"systemctl {action} {unit} failed: {exc}\n"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return 1, f"systemctl {action} {unit}: {detail}\n"
    if action == "stop":
        # Armed after the stop, never before: the guard is only meaningful for a
        # display manager that is actually down, and arming it against a stop
        # that failed would start a session nobody asked for.
        return 0, f"display manager {unit} stopped\n{_arm_dm_restore_guard()}\n"
    return 0, f"display manager {unit} {action}ed\n"


def _sysctl_path(name: str) -> Path:
    return Path("/proc/sys") / Path(*name.split("."))


def _lingerable_user(candidate: str | None) -> str | None:
    """Validate *candidate* as a local non-root account we may enable linger for.

    ``loginctl enable-linger`` is only ever wanted for the desktop user that owns
    the run, so anything else (root, a name that is not in the passwd database, a
    system account) is rejected here rather than passed on to loginctl.
    """
    if not candidate:
        return None
    try:
        entry = pwd.getpwnam(candidate)
    except (KeyError, ValueError):
        return None
    if entry.pw_uid < 1000:
        return None
    return entry.pw_name


def _loginctl(verb: str, user: str, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess:
    command = ["loginctl", verb, user, *args]
    try:
        return subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        # A synthetic result keeps callers free of exception handling.
        return subprocess.CompletedProcess(command, 1, "", str(exc))


#: Where logind records linger, one empty file per user.  This is what logind
#: itself reads, so it is the fallback probe when the query verbs disagree.
LINGER_MARKER_DIR = Path("/var/lib/systemd/linger")


def _linger_marker(user: str) -> bool | None:
    """Linger from logind's own marker file, or None if it cannot be read."""
    if not user or "/" in user or user in (".", ".."):
        return None
    try:
        return (LINGER_MARKER_DIR / user).exists()
    except OSError:
        return None


def linger_enabled(user: str) -> bool:
    """Whether loginctl keeps *user*'s manager alive with no session.

    ``loginctl show-linger`` is not available everywhere: it is a newer verb,
    and Pop!_OS 22.04 (systemd 249) answers "Unknown command verb" with no
    output.  A probe that trusts it therefore reports linger off on a machine
    where the run armed it, which made a dGPU power toggle refuse to stop the
    display manager it needed to stop.  ``show-user -p Linger`` answers on old
    and new systemd alike; the marker file is the fallback, since it is the
    thing logind acts on.
    """
    enabled, _ = linger_status(user)
    return enabled


def linger_status(user: str) -> tuple[bool, str]:
    """Linger for *user* plus how it was determined, for the ``status`` action."""
    result = _loginctl("show-user", user, "-p", "Linger")
    detail = (result.stdout or "").strip()
    if result.returncode == 0 and "=" in detail:
        value = detail.split("=", 1)[1].strip()
        return value == "yes", f"{detail} (loginctl show-user)"
    marker = _linger_marker(user)
    if marker is not None:
        return marker, f"{LINGER_MARKER_DIR / user}: {'present' if marker else 'absent'}"
    problem = (result.stderr or result.stdout or "").strip() or "no way to query linger"
    return False, problem


def _linger_enabled(user: str) -> bool:
    """Back-compatible alias for :func:`linger_enabled`."""
    return linger_enabled(user)


def _read_linger_state() -> dict[str, bool]:
    """Per-user record of whether linger was already on before the run."""
    try:
        data = json.loads(LINGER_STATE.read_text(encoding="utf-8"))
        return {str(k): bool(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_linger_state(state: dict[str, bool]) -> None:
    try:
        LINGER_STATE.parent.mkdir(parents=True, exist_ok=True)
        LINGER_STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def cmd_linger(action: str, username: str | None = None) -> tuple[int, str]:
    """Keep ``user@<uid>.service`` alive with or without a graphical session.

    A reboot-aware run lives in the test user's systemd *user* manager, which
    logind stops when that user's last session ends.  Stopping the display
    manager - which a discrete-GPU power toggle requires - would therefore kill
    the run along with it.  Linger keeps the user manager up for the duration of
    the run; ``off`` puts linger back the way it was rather than simply clearing
    it, so a machine that already had linger is left alone.
    """
    if action not in ("on", "off", "status"):
        return 2, "linger expects on|off|status\n"
    user = _lingerable_user(username)
    if user is None:
        return 2, "linger needs --user naming a local (uid >= 1000) account\n"

    if action == "status":
        enabled, detail = linger_status(user)
        return (0 if enabled else 1), detail + "\n"

    state = _read_linger_state()
    if action == "on":
        if user not in state:
            state[user] = _linger_enabled(user)
            _write_linger_state(state)
        result = _loginctl("enable-linger", user)
    else:
        was_on = state.pop(user, False)
        _write_linger_state(state)
        if was_on:
            # Linger predates the run: leave it alone and report what is there.
            # (This used to re-query with show-linger, a verb old systemd does
            # not have, so undoing a run reported a failure instead of a no-op.)
            enabled, detail = linger_status(user)
            return (0 if enabled else 1), f"linger left on for {user}: {detail}\n"
        result = _loginctl("disable-linger", user)

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return 1, f"linger {action} for {user} failed: {detail}\n"
    return 0, f"linger {action} for {user}\n"


def cmd_kernel_guard(action: str) -> tuple[int, str]:
    """Arm or disarm :data:`KERNEL_GUARD_SYSCTLS` for the duration of a run.

    Previous values are kept in :data:`KERNEL_GUARD_STATE` so disarming puts
    the machine back exactly as it was.  Idempotent in both directions: arming
    twice does not overwrite the saved snapshot, and disarming an unarmed
    machine succeeds.
    """
    if action not in ("on", "off", "status"):
        return 2, "kernel-guard expects on|off|status\n"

    def current() -> dict[str, str]:
        values: dict[str, str] = {}
        for name in list(KERNEL_GUARD_SYSCTLS) + list(KERNEL_GUARD_OPTIONAL_SYSCTLS):
            try:
                values[name] = _sysctl_path(name).read_text(encoding="utf-8").strip()
            except OSError:
                values[name] = "unreadable"
        return values

    if action == "status":
        armed = KERNEL_GUARD_STATE.is_file()
        lines = [f"armed: {armed}"]
        lines += [f"  {name} = {value}" for name, value in current().items()]
        return 0, "\n".join(lines) + "\n"

    if action == "on":
        # A state file does not mean the machine is armed.  The saved values live in
        # /var/lib/gui-testing and survive a reboot; the sysctls they describe do
        # not.  Reaching `on` with a stale file - a previous run that never got to
        # `off`, then a boot - used to print "kernel guard already armed" and change
        # nothing, and `--setup-only` reported "Armed panic-on-Oops for this run" on
        # a machine reading kernel.panic=0: the guard existed on paper only.  So
        # verify the values, and re-arm whatever fell back to the default.
        re_armed = KERNEL_GUARD_STATE.is_file()
        saved: dict[str, str] = {}
        if re_armed:
            try:
                loaded = json.loads(KERNEL_GUARD_STATE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    saved = {str(k): str(v) for k, v in loaded.items()}
            except (OSError, ValueError):
                saved = {}
        restored: list[str] = []
        for name, value in KERNEL_GUARD_SYSCTLS.items():
            path = _sysctl_path(name)
            try:
                previous = path.read_text(encoding="utf-8").strip()
                if previous != value:
                    saved.setdefault(name, previous)
                    path.write_text(value, encoding="utf-8")
                    restored.append(name)
            except OSError as exc:
                # Put back what we already changed; a partial arm is worse than none.
                for done_name in restored:
                    try:
                        _sysctl_path(done_name).write_text(saved.get(done_name, ""), encoding="utf-8")
                    except OSError:
                        pass
                return 1, f"could not arm {name}: {exc}\n"
        notes: list[str] = []
        for name, value in KERNEL_GUARD_OPTIONAL_SYSCTLS.items():
            path = _sysctl_path(name)
            try:
                previous = path.read_text(encoding="utf-8").strip()
                if previous != value:
                    saved.setdefault(name, previous)
                    path.write_text(value, encoding="utf-8")
                    notes.append(f"{name} -> {value}")
                else:
                    notes.append(f"{name} already {value}")
            except OSError as exc:
                # Nothing changed, so nothing of it goes in `saved`: `off` must not
                # write back a value this run never read.
                notes.append(f"{name} left at its current value ({exc})")
        try:
            KERNEL_GUARD_STATE.parent.mkdir(parents=True, exist_ok=True)
            KERNEL_GUARD_STATE.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            return 1, f"armed but could not save the previous values: {exc}\n"
        hard = current().get("kernel.hardlockup_panic", "?")
        nmi = current().get("kernel.nmi_watchdog", "?")
        detail = (
            "hard lockup detection: panic switch %s, NMI watchdog %s" % (hard, nmi)
            + ("" if nmi == "1" else " - a CPU stuck with interrupts off will not panic on this machine")
        )
        head = ("kernel guard re-armed (%s had fallen back to their default)"
                % ", ".join(restored)) if (re_armed and restored) else (
            "kernel guard already armed, values confirmed" if re_armed
            else "kernel guard armed (an Oops now reboots into the resume path)")
        return 0, (head + "; " + detail + "; " + "; ".join(notes) + "\n")

    # action == "off"
    if not KERNEL_GUARD_STATE.is_file():
        return 0, "kernel guard not armed\n"
    try:
        saved = json.loads(KERNEL_GUARD_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return 1, f"state file unreadable, sysctls left as they are: {exc}\n"
    problems: list[str] = []
    for name, value in saved.items():
        if value == "unreadable":
            continue
        try:
            _sysctl_path(name).write_text(value, encoding="utf-8")
        except OSError as exc:
            problems.append(f"{name}: {exc}")
    if not problems:
        try:
            KERNEL_GUARD_STATE.unlink()
        except OSError:
            pass
        return 0, "kernel guard disarmed\n"
    return 1, "kernel guard partially restored: " + "; ".join(problems) + "\n"


#: Where the boot-time recovery script looks for the "leave my setup alone" flag.
#: Must match :data:`harness.reboot.recovery.KEEP_SETUP_FLAG`; the check in
#: :func:`cmd_keep_setup` compares the two instead of trusting this copy, because
#: the recovery script is generated as POSIX shell and cannot import either one.
KEEP_SETUP_FLAG = "/var/lib/gui-testing/keep-setup"


def cmd_keep_setup(action: str) -> tuple[int, str]:
    """Ask the boot-time recovery unit to leave this machine's setup alone.

    The recovery unit restores the display manager, revokes the sudoers rule and
    deletes resume units whenever it finds no live run at boot.  That is right when
    a run died, and wrong when a *person* is driving the reboot - which is what
    happens while debugging a machine, and what happened on 2026-12-11: a manual
    reboot of the COSMIC box during a graphics transition tore down the arming, and
    the run ended on "no sudo access" even though its bundle and ledger were fine.

    Set as a file rather than a unit so it survives a reboot and cannot be confused
    with something a run owns.  It is deliberately unlimited and deliberately not
    set by a run: a run needs the recovery back as its backstop, so starting a run
    clears it and only ``--setup-only`` (a box left armed between runs) and explicit
    debugging turn it on.
    """
    if action not in ("on", "off", "status"):
        return 2, "keep-setup expects on|off|status\n"

    flag = Path(KEEP_SETUP_FLAG)
    try:  # the real definition, if the package is importable from here
        from .recovery import KEEP_SETUP_FLAG as authoritative

        if str(authoritative) != str(flag):
            return 1, (
                "keep-setup disagrees with harness.reboot.recovery: this module has "
                f"{KEEP_SETUP_FLAG!r}, recovery has {str(authoritative)!r}; the "
                "generated recovery script reads only one path, so refusing rather "
                "than setting a flag nothing reads\n"
            )
        flag = Path(authoritative)
    except ImportError:
        pass

    if action == "on":
        try:
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.write_text(
                f"set by the test harness at {time.strftime('%Y-%m-%dT%H:%M:%S')}\n"
                "the boot-time recovery leaves the sudoers rule, display-manager\n"
                "configuration and resume units alone while this file exists\n",
                encoding="utf-8",
            )
        except OSError as exc:
            return 1, f"could not set keep-setup: {exc}\n"
        return 0, f"keep-setup: ON ({flag})\n"
    if action == "off":
        try:
            flag.unlink()
        except FileNotFoundError:
            return 0, "keep-setup: already off\n"
        except OSError as exc:
            return 1, f"could not clear keep-setup: {exc}\n"
        return 0, f"keep-setup: OFF, {flag} removed\n"
    return 0, f"keep-setup: {'ON' if flag.exists() else 'OFF'} ({flag})\n"


def _journal_note(message: str) -> None:
    """Put *message* in the journal as root, best effort.

    The reboot verbs cannot report anything to their caller when they succeed -
    the kernel kills the process on the way down - so the only account of what
    they actually did is the journal of the boot that asked for it.  That is what
    a later reader needs: on 2026-12-11 the gap in the middle of a run was
    reconstructible only as "sudo ran the helper", with no way to tell from the
    records whether the kernel had begun restarting at all.
    """
    try:
        subprocess.run(
            ["logger", "-t", "gui-testing-reboot", message],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def arm_reboot_stall_detectors() -> list[str]:
    """Make a stall in the kernel's device shutdown loud and fatal.

    Returns what changed, for :func:`_journal_note`.  Everything here is best
    effort: a box that refuses ``kernel.hung_task_panic`` still gets the rest, and
    nothing is required because the machine is about to restart regardless.
    """
    notes: list[str] = []
    timeout_path = _sysctl_path("kernel.hung_task_timeout_secs")
    try:
        if timeout_path.read_text(encoding="utf-8").strip() in ("0", ""):
            timeout_path.write_text(REBOOT_STALL_TASK_TIMEOUT, encoding="utf-8")
            notes.append(f"kernel.hung_task_timeout_secs -> {REBOOT_STALL_TASK_TIMEOUT}")
    except OSError as exc:
        notes.append(f"kernel.hung_task_timeout_secs unchanged ({exc})")
    # `kernel.panic=0` is the distro default and means "hang at the panic screen".
    # Only that value is touched: an operator who set a nonzero timeout, or -1 to
    # keep the box up for a debugger, gets their choice honoured.
    panic_path = _sysctl_path("kernel.panic")
    try:
        if panic_path.read_text(encoding="utf-8").strip() == "0":
            panic_path.write_text(REBOOT_STALL_PANIC_REBOOT, encoding="utf-8")
            notes.append(f"kernel.panic -> {REBOOT_STALL_PANIC_REBOOT}")
    except OSError as exc:
        notes.append(f"kernel.panic unchanged ({exc})")
    for name, value in REBOOT_STALL_SYSCTLS.items():
        path = _sysctl_path(name)
        try:
            path.write_text(value, encoding="utf-8")
            notes.append(f"{name} -> {value}")
        except OSError as exc:
            notes.append(f"{name} unchanged ({exc})")
    return notes


def cmd_reboot() -> tuple[int, str]:
    """Force a reboot through the kernel reboot(2) syscall.

    This skips systemd entirely: no service-stop timeouts, no display server
    releasing the GPU, no initrd shutdown phase - the kernel goes straight to its
    device shutdown, which is exactly where the COSMIC machine stalled four times.
    It stays available because some setups need it and because it is the fastest
    way for a wedged box to come back, but it is no longer what a run asks for
    first (see :mod:`harness.reboot.system`), and it now arms the blocked-task
    detector so that a stall ends as a panic instead of an unbounded outage.
    """
    notes = arm_reboot_stall_detectors()
    _journal_note(
        "requesting reboot(2) directly (no systemd shutdown sequence); "
        + "; ".join(notes)
    )
    os.sync()
    sys.stdout.flush()
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        rc = libc.reboot(ctypes.c_uint(0x01234567))  # RB_AUTOBOOT
    except OSError as exc:
        return 1, f"reboot syscall unavailable: {exc}\n"
    if rc != 0:
        errno = ctypes.get_errno()
        return 1, f"reboot syscall failed: errno={errno} ({os.strerror(errno)})\n"
    # Success means the kernel is already tearing down; this process dies here.
    return 0, ""


def cmd_reboot_graceful() -> tuple[int, str]:
    """Ask systemd for an orderly reboot (services get to save state).

    The preferred way to reboot a machine whose tests just changed which GPU is
    driving the display: systemd stops the display manager and the power daemon
    first, so the kernel's device shutdown is not run underneath a compositor
    still holding the card.  The same stall detectors are armed here because the
    last step of an orderly shutdown is the same reboot(2) - and unlike the raw
    verb, an orderly shutdown *does* leave records behind, so a stall shows up as
    the last service named in a "Stopping" line instead of as silence.
    """
    notes = arm_reboot_stall_detectors()
    _journal_note("requesting an orderly reboot from systemd; " + "; ".join(notes))
    try:
        result = subprocess.run(
            ["systemctl", "reboot"], capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"systemctl reboot failed: {exc}\n"
    return (0, "") if result.returncode == 0 else (1, (result.stderr or "").strip() + "\n")


#: Fixed, argument-free journal reads, so the resume wrapper can put the boot that
#: just ended into the run bundle as evidence.  Only these command lines are
#: reachable: the value selects an entry, it is never appended to a command.
BOOT_LOG_COMMANDS = {
    "list": ["journalctl", "--list-boots", "--no-pager", "-n", "12"],
    "previous": [
        "journalctl", "-b", "-1", "--no-pager", "-o", "short-precise", "-n", "120",
    ],
    "previous-kernel": [
        "journalctl", "-b", "-1", "--no-pager", "-k", "-o", "short-precise", "-n", "60",
    ],
    "pstore": ["sh", "-c", "ls -la /sys/fs/pstore /var/lib/systemd/pstore 2>&1"],
}


def cmd_boot_log(which: str) -> tuple[int, str]:
    """Read back the previous boot's records (this box's journal needs root).

    Used by the resume wrapper: when a run comes back after the machine was
    silent, the useful question is what the machine said before it went quiet.
    Answering it by hand cost most of an hour on 2026-12-14; recorded in the
    bundle next to ``resume/outage.txt`` it answers itself.
    """
    command = BOOT_LOG_COMMANDS.get(which)
    if command is None:
        return 2, f"boot-log expects one of: {', '.join(sorted(BOOT_LOG_COMMANDS))}\n"
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{which}: {exc}\n"
    body = result.stdout or result.stderr or ""
    header = f"$ {' '.join(command)}\n"
    return (0, header + body) if result.returncode == 0 else (1, header + body)


def dispatch(action: str, args: Sequence[str], *, stdin_text: str | None = None) -> tuple[int, str]:
    """Perform one privileged primitive.  Returns ``(returncode, stdout)``."""
    if action == "read":
        return cmd_read(args[0])
    if action == "write":
        # Payload always travels on stdin, never in argv: nothing sensitive or
        # arbitrarily large ends up in the process list.
        return cmd_write(args[0], stdin_text if stdin_text is not None else sys.stdin.read())
    if action == "remove":
        return cmd_remove(args[0])
    if action == "cleanup-unit":
        return cmd_cleanup_unit(args[0])
    if action == "sysrq":
        return cmd_sysrq(args[0])
    if action == "dm":
        return cmd_dm(args[0]) if args else (2, "dm expects stop|start|restart\n")
    if action == "kernel-guard":
        return cmd_kernel_guard(args[0] if args else "status")
    if action == "linger":
        if not args:
            return 2, "linger expects on|off|status [user]\n"
        return cmd_linger(args[0], args[1] if len(args) > 1 else None)
    if action == "keep-setup":
        return cmd_keep_setup(args[0] if args else "status")
    if action == "boot-log":
        return cmd_boot_log(args[0] if args else "previous")
    if action == "reboot":
        return cmd_reboot()
    if action == "reboot-graceful":
        return cmd_reboot_graceful()
    return 2, f"unknown helper action: {action!r}\n"


# ---------------------------------------------------------------------------
# Client side (runs as the test user)
# ---------------------------------------------------------------------------


def helper_available() -> bool:
    return HELPER_PATH.is_file() and os.access(HELPER_PATH, os.X_OK)


def _invoke(args: Sequence[str], *, stdin_text: str | None = None, timeout: float, password: bool) -> str | None:
    """Run the wrapper through sudo (or directly when we are already root).

    Returns the helper's stdout on success, ``None`` on any failure.
    """
    if os.geteuid() == 0:
        rc, output = dispatch(args[0], args[1:], stdin_text=stdin_text)
        return output if rc == 0 else None
    cmd = (["sudo"] if password else ["sudo", "-n"]) + [str(HELPER_PATH)] + list(args)
    try:
        completed = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode == 0:
        return completed.stdout
    return None


def priv_read(path: Path | str, *, timeout: float = 20.0) -> str | None:
    result = _invoke(["read", str(path)], timeout=timeout, password=False)
    if result is None:
        # Passwordless sudo is unavailable (initial run before setup, or the
        # rule is gone): fall back to asking, which is what setup does anyway.
        result = _invoke(["read", str(path)], timeout=120.0, password=True)
    return result


def priv_write(path: Path | str, text: str, *, timeout: float = 20.0) -> bool:
    if _invoke(["write", str(path)], stdin_text=text, timeout=timeout, password=False) is None:
        return _invoke(["write", str(path)], stdin_text=text, timeout=120.0, password=True) is not None
    return True


def priv_remove(path: Path | str, *, timeout: float = 30.0) -> bool:
    if _invoke(["remove", str(path)], timeout=timeout, password=False) is None:
        return _invoke(["remove", str(path)], timeout=120.0, password=True) is not None
    return True


def priv_cleanup_unit(path: Path | str, *, timeout: float = 20.0) -> bool:
    if _invoke(["cleanup-unit", str(path)], timeout=timeout, password=False) is None:
        return _invoke(["cleanup-unit", str(path)], timeout=120.0, password=True) is not None
    return True


def priv_sysrq(value: str, *, timeout: float = 10.0) -> bool:
    return _invoke(["sysrq", value], timeout=timeout, password=False) is not None


def priv_dm(action: str, *, timeout: float = 120.0) -> bool:
    """Stop/start/restart the display manager through the helper."""
    return _invoke(["dm", action], timeout=timeout, password=False) is not None


def priv_kernel_guard(action: str, *, timeout: float = 30.0) -> bool:
    """Arm (``on``) or disarm (``off``) the panic-on-Oops safety net."""
    return _invoke(["kernel-guard", action], timeout=timeout, password=False) is not None


def priv_linger(action: str, user: str, *, timeout: float = 30.0) -> bool:
    """Arm (``on``) or disarm (``off``) linger for the desktop user.

    Needed because stopping the display manager would otherwise take the test
    user's systemd manager - and with it the running pytest - down with it.
    """
    return _invoke(["linger", action, user], timeout=timeout, password=False) is not None


def priv_reboot(*, timeout: float = 60.0) -> bool:
    return _invoke(["reboot"], timeout=timeout, password=False) is not None


def priv_reboot_graceful(*, timeout: float = 60.0) -> bool:
    return _invoke(["reboot-graceful"], timeout=timeout, password=False) is not None


def priv_boot_log(which: str = "previous", *, timeout: float = 60.0) -> str | None:
    """Read one of the fixed journal views back as root.

    ``None`` means it could not be read - no helper, or no passwordless sudo -
    which is a gap in the evidence, never a reason to fail a test.
    """
    return _invoke(["boot-log", which], timeout=timeout, password=False)


def priv_cleanup_sudoers(*, timeout: float = 20.0) -> bool:
    """Remove the passwordless sudoers rule via the (root-owned) helper."""
    if os.geteuid() == 0:
        try:
            SUDOERS_FILE.unlink()
            return True
        except OSError:
            return False
    if not helper_available():
        return False
    # ``cleanup`` lives in the CLI so the rule removal stays next to the state
    # it belongs to; the wrapper runs as root, so it can unlink the file itself.
    try:
        completed = subprocess.run(
            ["sudo", "-n", str(HELPER_PATH), "cleanup"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0
