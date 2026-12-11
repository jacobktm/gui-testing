"""Reboot-aware helpers shared by every test suite.

Public entry points::

    from harness.reboot import prepare_reboot, finish_reboot

    setup = prepare_reboot(run_dir, pytest_args=["tests/..."])
    ...
    finish_reboot(username=setup.username)

``prepare_reboot`` detects the desktop (GNOME/gdm, COSMIC/greetd), enables
autologin for the *graphical* user, and installs a systemd user unit that
re-runs pytest after the reboot.  ``finish_reboot`` undoes both.

The individual pieces are exposed for tests and for manual recovery::

    python -m harness.reboot status
    python -m harness.reboot restore
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os
import pwd
import subprocess
import sys

from .autostart import (
    ATTEMPT_OVERHEAD,
    MIN_ATTEMPT_BUDGET,
    NO_PROGRESS_LIMIT,
    ResumePlan,
    attempt_budget,
    install_resume_unit,
    remove_resume_unit,
)
from .helper import HELPER_PATH, UNIT_FILE_NAME, priv_cleanup_sudoers, priv_cleanup_unit
from .idle import disable_idle, restore_idle, save_idle_state
from .resume import (
    load_completed,
    load_completed_messages,
    record_completed,
    resume_dir,
)
from .session import (
    AutologinManager,
    AutologinResult,
    DesktopSession,
    detect_desktop,
    detect_display_manager,
    detect_gui_user,
    detect_session,
    render_cosmic_autologin,
    render_gdm_autologin,
    render_lightdm_autologin,
    render_sddm_autologin,
    force_restore_autologin,
    restore_autologin,
)

__all__ = [
    "AutologinManager",
    "AutologinResult",
    "DesktopSession",
    "RebootSetup",
    "ResumePlan",
    "attempt_budget",
    "detect_desktop",
    "detect_display_manager",
    "detect_gui_user",
    "detect_session",
    "disable_idle",
    "finish_reboot",
    "force_restore_autologin",
    "install_resume_unit",
    "load_completed",
    "prepare_reboot",
    "record_completed",
    "remove_resume_unit",
    "render_cosmic_autologin",
    "render_gdm_autologin",
    "render_lightdm_autologin",
    "render_sddm_autologin",
    "restore_autologin",
    "restore_idle",
    "resume_dir",
    "save_idle_state",
]


@dataclass(frozen=True)
class RebootSetup:
    """Result of preparing a session for reboot/resume testing."""

    session: DesktopSession
    autologin: AutologinResult
    resume: ResumePlan

    @property
    def username(self) -> str:
        return self.session.username

    @property
    def prepared(self) -> bool:
        return self.autologin.enabled and self.resume.installed

    def describe(self) -> str:
        parts = [
            f"desktop={self.session.desktop}",
            f"display_manager={self.session.display_manager}",
            f"user={self.session.username}",
            f"autologin={'ok' if self.autologin.enabled else 'off'}",
            f"resume_unit={'ok' if self.resume.installed else 'off'}",
        ]
        if not self.autologin.enabled and self.autologin.reason:
            parts.append(f"autologin_reason={self.autologin.reason}")
        if not self.resume.installed and self.resume.reason:
            parts.append(f"resume_reason={self.resume.reason}")
        return " ".join(parts)


def prepare_reboot(
    run_dir: Path | str,
    *,
    username: str | None = None,
    pytest_args: list[str] | None = None,
    workdir: Path | str | None = None,
    python: str | None = None,
    max_attempts: int = MIN_ATTEMPT_BUDGET,
) -> RebootSetup:
    """Enable autologin and install the pytest resume unit for ``run_dir``."""
    session = detect_session(username)
    autologin = AutologinManager(session).enable()
    resume = install_resume_unit(
        run_dir,
        username=session.username,
        pytest_args=pytest_args,
        workdir=workdir,
        python=python,
        max_attempts=max_attempts,
    )
    return RebootSetup(session=session, autologin=autologin, resume=resume)


def finish_reboot(*, username: str | None = None, revoke_sudoers: bool = True) -> bool:
    """Remove the resume unit and restore the original autologin config.

    Tries multiple users and locations to ensure cleanup happens even if
    the detected user is wrong (common on Pop!_OS GNOME/COSMIC).

    ``revoke_sudoers=False`` keeps the passwordless sudo rule in place; the
    caller is then responsible for removing it *after* its last reboot
    attempt (conftest does).  Either way the boot-time recovery unit
    (:mod:`harness.reboot.recovery`) guarantees the grant cannot outlive the
    run.
    """
    print("[finish_reboot] START", file=sys.stderr, flush=True)
    try:
        target = username or detect_gui_user()
    except Exception as e:
        print(f"[finish_reboot] detect_gui_user failed: {e}", file=sys.stderr, flush=True)
        target = "system76"
    print(f"[finish_reboot] target user: {target}", file=sys.stderr, flush=True)
    # Try the detected user and the current user.
    users_to_try = [target]
    try:
        current = pwd.getpwuid(os.getuid()).pw_name
        if current not in users_to_try:
            users_to_try.append(current)
    except KeyError:
        pass

    unit_removed = False
    # Remove unit files directly (skip systemctl which can hang).  The helper
    # also clears the ``.wants`` symlink, and only accepts harness unit paths.
    for u in users_to_try:
        print(f"[finish_reboot] removing resume unit for {u}", file=sys.stderr, flush=True)
        try:
            from .autostart import unit_path_for, wants_path_for
            unit_file = unit_path_for(u)
            for leftover in (unit_file, wants_path_for(u)):
                try:
                    leftover.unlink()
                    unit_removed = True
                    print(f"[finish_reboot] removed unit file: {leftover}", file=sys.stderr, flush=True)
                except FileNotFoundError:
                    unit_removed = True
                except OSError:
                    if priv_cleanup_unit(unit_file):
                        unit_removed = True
        except Exception as e:
            print(f"[finish_reboot] remove_resume_unit({u}) exception: {e}", file=sys.stderr, flush=True)

    # Also try to find unit files in all home directories.
    try:
        homes = list(Path("/home").iterdir())
    except OSError:
        homes = []
    for home in homes:
        if not home.is_dir():
            continue
        unit_dir = home / ".config" / "systemd" / "user"
        unit_file = unit_dir / UNIT_FILE_NAME
        wants_file = unit_dir / "graphical-session.target.wants" / UNIT_FILE_NAME
        if unit_file.exists() or wants_file.is_symlink():
            print(f"[finish_reboot] found unit file: {unit_file}", file=sys.stderr, flush=True)
            for leftover in (unit_file, wants_file):
                try:
                    leftover.unlink()
                    unit_removed = True
                except FileNotFoundError:
                    pass
                except OSError:
                    if priv_cleanup_unit(unit_file):
                        unit_removed = True

    # For COSMIC, try force_restore first (doesn't depend on state file).
    restored = False
    if os.geteuid() == 0:
        # Already root (e.g. the boot-time recovery unit invoking ``recover``
        # through the helper): work in-process, because the sudoers grant may
        # already be revoked and shelling out to the helper would fail.
        try:
            restored = force_restore_autologin()
            print(f"[finish_reboot] in-process force_restore (root): {restored}", file=sys.stderr, flush=True)
        except Exception as e:
            print(f"[finish_reboot] in-process force_restore exception: {e}", file=sys.stderr, flush=True)
    else:
        # Try via the whitelisted privileged helper.
        try:
            r = subprocess.run(
                ["sudo", "-n", str(HELPER_PATH), "force-restore"],
                capture_output=True, text=True, timeout=10,
            )
            print(f"[finish_reboot] sudo force-restore: rc={r.returncode} stdout={r.stdout.strip()} stderr={r.stderr.strip()}", file=sys.stderr, flush=True)
            if r.returncode == 0:
                restored = True
        except Exception as e:
            print(f"[finish_reboot] sudo force-restore exception: {e}", file=sys.stderr, flush=True)
        if not restored:
            # Fallback: try in-process (works on readable-but-not-writable configs).
            try:
                restored = force_restore_autologin()
                print(f"[finish_reboot] in-process force_restore: {restored}", file=sys.stderr, flush=True)
            except Exception as e:
                print(f"[finish_reboot] in-process force_restore exception: {e}", file=sys.stderr, flush=True)
    if not restored:
        restored = restore_autologin()
        print(f"[finish_reboot] restore_autologin: {restored}", file=sys.stderr, flush=True)
    # Clean up persistent reboot markers for every run directory.
    try:
        # Find and remove persistent markers in all run dirs.
        artifacts_root = Path(os.environ.get("GUI_TESTING_ARTIFACTS", "artifacts"))
        if not artifacts_root.is_absolute():
            artifacts_root = Path.cwd() / artifacts_root
        for marker in artifacts_root.glob("*/reboot-marker"):
            try:
                marker.unlink()
            except OSError:
                pass
    except Exception:
        pass

    # The run armed three things: autologin, the kernel guard (panic on Oops) and
    # linger.  Only pytest.sh's exit trap undid the last two, and that trap does
    # not run when a run finishes on a resumed boot: the session finish reboots
    # the machine before the shell gets the chance.  The full run of 2026-12-11
    # ended that way and left linger on for the test user; the kernel guard went
    # back only because the run's final reboot reset the sysctls, which is not
    # something to rely on for a run that ends without rebooting.  Undo all three
    # here, through the same privileged grants, and only for users the harness
    # itself recorded - turning off a linger flag that predates the run would be
    # the harness changing a machine it was only borrowing.
    try:
        from .helper import LINGER_STATE, priv_kernel_guard, priv_linger, priv_read

        if not priv_kernel_guard("off"):
            print("[finish_reboot] kernel guard: could not confirm disarmed", file=sys.stderr, flush=True)
        armed: list[str] = []
        state_text = priv_read(LINGER_STATE)
        if state_text:
            try:
                armed = sorted(json.loads(state_text))
            except ValueError:
                armed = []
        for user in armed:
            if priv_linger("off", user):
                print(f"[finish_reboot] linger disarmed for {user}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"[finish_reboot] safety net disarm failed: {e}", file=sys.stderr, flush=True)

    # Also try to clean up sudoers (best-effort).  Removal goes through the
    # helper; the grant is never rewritten, only revoked.  Callers that still
    # need to reboot after this pass revoke_sudoers=False and revoke it
    # themselves; the boot-time recovery unit is the backstop either way.
    if revoke_sudoers and priv_cleanup_sudoers():
        print("[finish_reboot] removed sudoers rule", file=sys.stderr, flush=True)
    return bool(unit_removed or restored)
