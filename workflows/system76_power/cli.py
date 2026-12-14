from __future__ import annotations

import time

from handlers.system76_power import System76Power
from handlers.system76_power.power_state import load_switchable_state as _load_switchable, save_switchable_state as _save_switchable
from harness.reboot.system import setup_autologin as _setup_autologin

from .graphics_transitions import GraphicsTransitionMixin

from harness.workflows.base import Workflow, WorkflowResult

#: How long the display server gets to release the discrete GPU after it has
#: been stopped - the toggle is refused rather than attempted if it does not.
_GPU_IDLE_WAIT_SEC = 30

#: How long the display server is given to come back before the workflow
#: returns, so a later GUI test is not handed a session that is still starting.
_DISPLAY_SETTLE_SEC = 20

#: Extra time afterwards for a real user session to appear rather than a login
#: screen: autologin has to log the user back in, start the compositor, and give
#: dotool something to drive.  A greeter that never becomes a session leaves
#: every later GUI test clicking at a login screen, so this wait is what makes
#: that visible as a cause instead of a mystery.
_SESSION_WAIT_SEC = 180


def _reboot_and_wait(handler, graceful: bool = False) -> bool:
    """Reboot and wait (kept as a module-level name for test patchability)."""
    from .util import reboot_and_wait

    return reboot_and_wait(handler, graceful=graceful)


class System76PowerCLIWorkflow(Workflow, GraphicsTransitionMixin):
    def query_profile(self, item_id: str = "cli.power_profiles_can_be_queried_and_set") -> WorkflowResult:
        handler = System76Power(
            test_id="system76_power.cli.profile",
            item_id=item_id,
            phase="verify",
            artifacts=self.artifacts,
        )
        profile = handler.get_perf_profile()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.record_item(item_id, status="passed" if profile in handler.perf_profiles else "failed")
                self.artifacts.save_text(item_id, "verify", f"profile: {profile}\n", step="query")
            except Exception:
                pass
        return WorkflowResult(success=profile in handler.perf_profiles, item_id=item_id, summary=f"profile={profile}", data={"profile": profile})

    def set_profile(self, profile: str, item_id: str = "cli.power_profiles_can_be_queried_and_set") -> WorkflowResult:
        handler = System76Power(
            test_id="system76_power.cli.profile",
            item_id=item_id,
            phase="action",
            artifacts=self.artifacts,
        )
        ok = handler.switch_perf_profile(profile)
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "action", f"set:{profile}\n", step="set")
            except Exception:
                pass
        return WorkflowResult(success=ok, item_id=item_id, summary=f"set:{profile}", data={"profile": profile})

    def _gui_verify_graphics_mode(self, target: str, detect_item_id: str | None = None) -> bool | None:
        """Visually verify the desktop shows graphics mode as *target*.

        Returns ``True``/``False`` on flavors that expose the graphics-switching
        UI — Pop!_OS 22.04 shows the active mode in the system extension, so a
        transition that cannot be confirmed visually has not changed the
        user-visible state, and every failure in this path is ``False``
        (required evidence, not best effort).  Returns ``None`` only for
        flavors without that UI.
        """
        from harness.platform import detect_platform, get_flavor_for_os_id

        os_id = detect_platform().os_id
        if not get_flavor_for_os_id(os_id).supports_graphics_switching():
            return None
        gui_wf = None
        try:
            from .gui import System76PowerGUIWorkflow

            gui_wf = System76PowerGUIWorkflow(artifacts=self.artifacts)
            # No open here: detect_graphics_mode clears and opens the panel at
            # the start of every attempt, so opening first only doubles the
            # click sequence (~6s and a second tray toggle per transition).
            kwargs = {"os_id": os_id, "target": target}
            if detect_item_id:
                kwargs["item_id"] = detect_item_id
            det = gui_wf.detect_graphics_mode(**kwargs)
            detected = ((det.data or {}).get("graphics") or "").lower()
            ok = bool(det.success) and detected == target.lower()
            if not ok:
                print(
                    f"  [gui_verify] GUI did not confirm {target!r}: detected={detected!r} ({det.summary})",
                    flush=True,
                )
            return ok
        except Exception as exc:
            print(f"  [gui_verify] failed: {exc}", flush=True)
            return False
        finally:
            # Leave any opened panel/notification closed for the next test.
            try:
                if gui_wf is not None:
                    gui_wf.dismiss_menus()
            except Exception:
                pass

    # --- GraphicsTransitionMixin hooks (CLI driver) -------------------------

    def _make_handler(self, item_id: str, phase: str):
        return System76Power(
            test_id="system76_power.cli.graphics",
            item_id=item_id,
            phase=phase,
            artifacts=self.artifacts,
        )

    def _switch_graphics_mode(self, handler, target: str) -> tuple[bool, str, str]:
        result = handler._run(["system76-power", "graphics", target], check=False)
        out = (result.get("stdout") or "").strip()
        err = (result.get("stderr") or "").strip()
        print(f"  system76-power graphics {target}: rc={result.get('returncode')} output={out!r}", flush=True)
        return result.get("returncode") in (0, None), out, err

    def _gui_verify_transition(self, target: str, item_id: str) -> bool | None:
        return self._gui_verify_graphics_mode(target, detect_item_id=f"{item_id}.gui")

    # --- mixin entry points (historical CLI signatures preserved) -----------

    def transition_to_hybrid(self, item_id: str = "cli.graphics_transition.to_hybrid") -> WorkflowResult:
        return self._transition_to_hybrid_core(item_id=item_id)

    def transition_graphics(self, source: str, target: str, item_id: str = "cli.graphics_transitions") -> WorkflowResult:
        return self._transition_graphics_core(source, target, item_id=item_id)

    def verify_cli_graphics_reflected_in_extension(self, item_id: str = "cli.graphics_transition") -> WorkflowResult:
        """Aggregate GUI verification from all CLI graphics transitions.

        On flavors that expose the graphics-switching UI every transition that
        ran must have been visually confirmed: a ``False`` *or missing*
        (``None``) ``gui_verified`` counts as a failure here.  Only flavors
        without that UI — or runs where no transition executed — skip.
        """
        from harness.platform import detect_platform, get_flavor_for_os_id

        os_id = detect_platform().os_id
        if not get_flavor_for_os_id(os_id).supports_graphics_switching():
            return WorkflowResult(
                success=True,
                item_id=item_id,
                summary=f"{os_id} has no graphics-switching UI",
                data={"skipped": True},
            )

        modes = ["nvidia", "integrated", "hybrid", "compute"]
        pairs = [(s, t) for s in modes for t in modes if s != t]

        gui_results = []
        for source, target in pairs:
            trans_item_id = f"{item_id}.{source}_to_{target}"
            progress = self.resume_progress(trans_item_id, kind="graphics_transition")
            results = progress.get("results", [])
            entry = next(
                (e for e in results if e.get("from") == source and e.get("to") == target),
                None,
            )
            gui_results.append({
                "from": source,
                "to": target,
                "gui_verified": entry.get("gui_verified") if isinstance(entry, dict) else None,
                "ran": isinstance(entry, dict),
            })

        ran = [r for r in gui_results if r["ran"]]
        if not ran:
            return WorkflowResult(
                success=True,
                item_id=item_id,
                summary="no transitions ran (the transition tests cover that)",
                data={"gui_results": gui_results, "skipped": True},
            )

        missing = [r for r in ran if r["gui_verified"] is None]
        failed = [r for r in ran if r["gui_verified"] is False]
        confirmed = len(ran) - len(missing) - len(failed)
        summary = f"gui_reflected: {confirmed}/{len(ran)} confirmed"
        if missing:
            summary += f", no GUI verification: {len(missing)}"
        if failed:
            summary += f", GUI mismatched: {len(failed)}"
        return WorkflowResult(
            success=confirmed == len(ran),
            item_id=item_id,
            summary=summary,
            data={"gui_results": gui_results},
        )

    def check_brightness_after_reboot(self, item_id: str = "cli.brightness_restart") -> WorkflowResult:
        """Verify screen brightness is preserved across a system reboot.

        Sets brightness to 50%, reboots, then checks if brightness is still
        at the same level after the daemon settles.
        """
        import sys
        import time
        import os
        from pathlib import Path
        from harness.brightness import get_brightness, get_max_brightness, BrightnessHandler

        handler = System76Power(
            test_id="system76_power.cli.brightness_restart",
            item_id=item_id,
            phase="action",
            artifacts=self.artifacts,
        )

        def log(msg):
            print(msg, file=sys.stderr, flush=True)

        # Load persisted state.
        log(f"[brightness_reboot] artifacts={self.artifacts is not None} run_dir={getattr(self.artifacts, 'run_dir', None) if self.artifacts else None}")
        state = self.load_persisted_state(item_id, phase="state")
        log(f"[brightness_reboot] loaded state: {state}")
        if state is None and self.artifacts is not None:
            try:
                sd = self.artifacts.phase_dir(item_id, "state", create=False)
                log(f"[brightness_reboot] state dir on resume: {sd} exists={sd.exists()}")
                if sd.exists():
                    log(f"[brightness_reboot] state files on resume: {list(sd.iterdir())}")
            except Exception as e:
                log(f"[brightness_reboot] state dir check on resume failed: {e}")


        # Already completed.
        if isinstance(state, dict) and state.get("phase") == "done":
            log("[brightness_reboot] already done")
            return WorkflowResult(success=state.get("ok", True), item_id=item_id, summary="done", data={"ok": state.get("ok", True)})

        # Resumed after reboot: verify brightness preserved.
        if isinstance(state, dict) and state.get("phase") == "rebooting":
            settled = state.get("settled")
            log(f"[brightness_reboot] resumed after reboot, settled={settled}")
            # Check current profile (informational only).
            try:
                prof = handler.get_perf_profile()
                log(f"[brightness_reboot] current profile after reboot: {prof}")
            except Exception as e:
                log(f"[brightness_reboot] profile check failed: {e}")

            # Wait for the daemon to settle, reading brightness until it stabilizes.
            time.sleep(10)
            readings = []
            prev = None
            stable_count = 0
            for i in range(60):
                time.sleep(2)
                after = get_brightness()
                readings.append(after)
                log(f"[brightness_reboot] reading {i}: {after}")
                if after is not None and after == prev:
                    stable_count += 1
                    if stable_count >= 5:
                        break
                else:
                    stable_count = 0
                prev = after
            after = readings[-1] if readings else get_brightness()
            max_b = get_max_brightness()
            log(f"[brightness_reboot] final after={after} max={max_b} readings={readings}")
            if after is None or max_b is None or settled is None:
                self.persist_state(item_id, "state", {"kind": "brightness_restart", "phase": "done", "ok": False, "after": after, "max": max_b, "settled": settled, "readings": readings})
                return WorkflowResult(success=False, item_id=item_id, summary="no backlight after reboot")

            tolerance = max(1, max_b // 20)
            ok = abs(after - settled) <= tolerance
            log(f"[brightness_reboot] settled={settled} after={after} tolerance={tolerance} ok={ok}")

            self.persist_state(item_id, "state", {"kind": "brightness_restart", "phase": "done", "ok": ok, "after": after, "max": max_b, "settled": settled, "readings": readings})
            if self.artifacts is not None and item_id:
                try:
                    self.artifacts.save_text(item_id, "verify", f"settled={settled} after={after} tolerance={tolerance} ok={ok}\nreadings={readings}\n", step="after_reboot")
                except Exception:
                    pass

            if self.artifacts is not None and item_id:
                try:
                    self.artifacts.record_item(item_id, status="passed" if ok else "failed")
                except Exception:
                    pass
            return WorkflowResult(success=ok, item_id=item_id, summary=f"settled={settled} after={after} ok={ok}", data={"ok": ok, "after": after, "settled": settled, "readings": readings})

        # No guard needed - save_state is fixed. If state is missing on resume,
        # the test runs as first invocation (saves state, reboots).

        # First invocation: set brightness to 50%, reboot, check if preserved.
        bh = BrightnessHandler()
        bh.set_brightness_percent(50)
        time.sleep(10)
        # Read multiple times to ensure it's settled
        current = None
        for _ in range(10):
            time.sleep(2)
            current = get_brightness()
            if current is not None:
                break
        # Let it settle a bit more
        time.sleep(10)
        current = get_brightness()
        max_b = get_max_brightness()
        log(f"[brightness_reboot] first invocation, brightness={current}/{max_b} (set to 50%)")
        if current is None:
            return WorkflowResult(success=False, item_id=item_id, summary="no backlight")

        # Record status before reboot.
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.record_item(item_id, status="passed")
            except Exception:
                pass

        try:
            boot_id_before = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except Exception:
            boot_id_before = None

        self.persist_state(item_id, "state", {"kind": "brightness_restart", "phase": "rebooting", "boot_id_before": boot_id_before, "settled": current})
        # Verify state was actually saved before rebooting.
        import os as _os
        try:
            _os.sync()
        except Exception:
            pass
        verified_save = False
        for attempt in range(5):
            loaded = self.load_persisted_state(item_id, phase="state")
            if isinstance(loaded, dict) and loaded.get("phase") == "rebooting":
                verified_save = True
                log(f"[brightness_reboot] state verified saved (attempt {attempt+1})")
                break
            log(f"[brightness_reboot] state NOT found (attempt {attempt+1}), retrying...")
            time.sleep(1)
            self.persist_state(item_id, "state", {"kind": "brightness_restart", "phase": "rebooting", "boot_id_before": boot_id_before, "settled": current})
            try:
                _os.sync()
            except Exception:
                pass

        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "setup", f"brightness={current}/{max_b}\n", step="before_reboot")
            except Exception as e:
                log(f"[brightness_reboot] save_text failed: {e}")
        try:
            _os.sync()
        except Exception:
            pass

        if not verified_save:
            log("[brightness_reboot] FAILED to persist state - aborting reboot")
            return WorkflowResult(success=False, item_id=item_id, summary="failed to persist state before reboot")




        _setup_autologin()
        # Brightness preservation depends on a normal (graceful) shutdown:
        # services get to run their save/restore logic.  The instant reboot(2)
        # syscall skips that and produces a different (lower) brightness.
        log("[brightness_reboot] rebooting now (graceful)")
        if not _reboot_and_wait(handler, graceful=True):
            # Leave the saved phase "rebooting" in place: a later attempt takes
            # the resume branch and verifies whatever state the machine is in.
            log("[brightness_reboot] reboot did not happen")
            return WorkflowResult(success=False, item_id=item_id, summary="reboot did not happen", data={"ok": False})
        return WorkflowResult(success=True, item_id=item_id, summary="brightness=" + str(current) + ", rebooting")

    def verify_cli_profile_reflected(self, source: str, target: str, os_id: str | None = None, item_id: str = "cli.profile_reflected") -> WorkflowResult:
        """Switch profile via CLI (source -> target), verify the GUI reflects it.

        The center-screen dismissal click after the switch is deliberate:
        a profile-change toast may still cover the panel (ESC does not work
        on COSMIC; the center click is always safe for this flow).  The
        outcome is persisted (kind="profile_reflected") so
        verify_all_cli_profiles_reflected_in_extension can aggregate it.
        """
        import time

        handler = System76Power(
            test_id="system76_power.cli.profile",
            item_id=item_id,
            phase="action",
            artifacts=self.artifacts,
        )
        handler.switch_perf_profile(source)
        time.sleep(15)
        handler.switch_perf_profile(target)
        time.sleep(25)
        # Dismiss lingering profile-change pop-ups with the app's
        # always-safe double center click (logged by dismiss_menus).
        try:
            from .gui import System76PowerGUIWorkflow
            System76PowerGUIWorkflow(artifacts=self.artifacts).dismiss_menus()
        except Exception:
            pass
        time.sleep(1)

        from .transitions import ProfileTransitionWorkflow
        res = ProfileTransitionWorkflow(artifacts=self.artifacts).validate_profile(
            target, os_id, item_id=item_id,
        )
        self.persist_state(item_id, "state", {
            "kind": "profile_reflected",
            "target": target,
            "verified": bool(res.success),
            "summary": res.summary,
        })
        return res

    def verify_all_cli_profiles_reflected_in_extension(self, item_id: str = "cli.profile_reflected") -> WorkflowResult:
        """Aggregate: check that all CLI power profile changes were reflected in extension.

        Does NOT run any transitions itself.  Checks persisted state written
        by verify_cli_profile_reflected under ``{item_id}.{s}_to_{t}`` for
        every edge of the (static) profile circuit — chain rotation reorders
        but never changes the edge set.  Each target profile must have been
        verified by at least one transition.
        """
        from .transitions import PERF_PROFILE_CIRCUIT

        target_verified = {"performance": False, "balanced": False, "battery": False}
        target_details = {"performance": [], "balanced": [], "battery": []}
        any_ran = False
        for source, target in PERF_PROFILE_CIRCUIT:
            trans_name = f"{source}_to_{target}"
            state = self.load_persisted_state(f"{item_id}.{trans_name}", phase="state")
            verified = None
            if isinstance(state, dict) and state.get("kind") == "profile_reflected":
                verified = state.get("verified")
            if verified is not None:
                any_ran = True
                if verified:
                    target_verified[target] = True
                target_details[target].append({"transition": trans_name, "verified": verified})

        if not any_ran:
            return WorkflowResult(
                success=True,
                item_id=item_id,
                summary="no profile verification data (transitions not run)",
                data={"target_verified": target_verified, "skipped": True},
            )

        all_ok = all(target_verified.values())
        results = [{"target": t, "verified": v, "details": target_details[t]} for t, v in target_verified.items()]
        failed = [t for t, v in target_verified.items() if not v]
        summary = f"profile_reflected: {sum(target_verified.values())}/3 profiles verified"
        if failed:
            summary += f" (missing: {', '.join(failed)})"
        return WorkflowResult(
            success=all_ok,
            item_id=item_id,
            summary=summary,
            data={"results": results, "target_verified": target_verified},
        )

    def get_graphics_power(self, item_id: str = "cli.graphics_power") -> WorkflowResult:
        handler = System76Power(
            test_id="system76_power.cli.graphics_power",
            item_id=item_id,
            phase="verify",
            artifacts=self.artifacts,
        )
        p = handler.get_graphics_power()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "verify", f"power:{p}\n", step="query")
            except Exception:
                pass
        return WorkflowResult(success=p in ("on", "off", None), item_id=item_id, summary=str(p), data={"power": p})

    def _make_dgpu_idle(self, item_id: str) -> WorkflowResult | None:
        """Return ``None`` when the discrete GPU can be unbound safely.

        Powering the dGPU off underneath a process that still has it open is not
        a recoverable failure.  On nvidia-open 595 the driver unload trips a
        NULL deref in ``nvidia_modeset`` and the kernel dies with interrupts
        disabled: the machine goes headless but keeps renewing its DHCP lease,
        so nothing resumes and the run sits there until someone presses the
        power button.  Stopping the display server first is what makes the
        toggle safe; when that is not possible the test is *skipped* with the
        reason recorded, never attempted.
        """
        from handlers.system76_power.system76_power import device_holders

        holders = device_holders()
        if not holders:
            return None

        safe, detail = self._display_can_stop_safely()
        if not safe:
            return self._gpu_busy_result(item_id, holders, detail)

        from harness.reboot.helper import helper_available, priv_dm

        if not helper_available() or not priv_dm("stop"):
            return self._gpu_busy_result(
                item_id, holders, "no privileged helper available to stop the display server"
            )
        self._display_stopped = True
        self._display_stop_item = item_id
        try:
            from harness.cleanup import register_cleanup

            register_cleanup(self._restore_display)
        except Exception:
            pass

        # The session has to actually let go of the device, not just be stopped.
        deadline = time.monotonic() + _GPU_IDLE_WAIT_SEC
        while time.monotonic() < deadline:
            holders = device_holders()
            if not holders:
                return None
            time.sleep(2)
        return self._gpu_busy_result(
            item_id, holders,
            f"still in use {_GPU_IDLE_WAIT_SEC}s after stopping the display server",
        )

    @staticmethod
    def _display_can_stop_safely() -> tuple[bool, str]:
        """Whether stopping the display server would take this run with it.

        Two independent things have to hold.  logind stops the user's systemd
        manager when their last session ends, and a resumed run lives inside
        that manager, so it needs linger - which ``pytest.sh`` arms for the run
        and the recovery unit puts back.  And the run must not itself be a child
        of the graphical session it is about to kill: see
        :meth:`_run_survives_session_death`.
        """
        import os
        import pwd

        from harness.reboot.helper import linger_enabled, linger_status

        user = os.environ.get("USER") or pwd.getpwuid(os.getuid()).pw_name
        if not linger_enabled(user):
            return False, (
                f"linger is off for {user}; stopping the display server would end "
                f"this run ({linger_status(user)[1]})"
            )
        survives, why = System76PowerCLIWorkflow._run_survives_session_death()
        if not survives:
            return False, why
        return True, user

    @staticmethod
    def _run_survives_session_death() -> tuple[bool, str]:
        """Whether this process outlives the graphical session.

        A resumed run is started by the user-side resume unit, so it lives in a
        cgroup under ``user@<uid>.service`` and a display-manager restart cannot
        reach it.  A run started from a terminal on the desktop instead lives in
        that session's ``session-<n>.scope``, and stopping the display manager
        asks logind to end precisely that scope: the run would be killed halfway
        through a graphics-mode change, which is the worst possible moment to
        lose it.  A run over SSH is in a session scope too, but a *different*
        one, so the scope name is resolved to its logind session and the session
        type decides - never an environment variable, which a re-parented
        process keeps inheriting long after it stopped being true.
        """
        import re
        import subprocess
        from pathlib import Path

        try:
            cgroup = Path("/proc/self/cgroup").read_text(encoding="utf-8")
        except OSError as exc:
            return False, f"could not read /proc/self/cgroup: {exc}"
        match = re.search(r"session-([A-Za-z0-9_-]+)\.scope", cgroup)
        if not match:
            safe, why = System76PowerCLIWorkflow._unit_survives_session_death(cgroup)
            return safe, why
        session_id = match.group(1)
        try:
            result = subprocess.run(
                ["loginctl", "show-session", session_id, "-p", "Type"],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            # Unresolvable: assume the worst, because the failure mode is a run
            # killed in the middle of a graphics-mode change.
            return False, f"could not classify session {session_id}: {exc}"
        session_type = (result.stdout or "").partition("=")[2].strip().lower()
        if session_type in ("x11", "wayland"):
            return False, (
                f"this run belongs to graphical session {session_id} ({session_type}); "
                "stopping the display server would kill it. Start the run over SSH, "
                "or let the resume unit start it after a reboot."
            )
        return True, f"run belongs to non-graphical session {session_id} ({session_type or 'unknown type'})"

    @staticmethod
    def _unit_survives_session_death(cgroup: str) -> tuple[bool, str]:
        """Whether the systemd unit this process runs in outlives the session.

        Living under ``user@<uid>.service`` is not sufficient by itself: a unit
        with ``PartOf=graphical-session.target`` (or ``BindsTo=``) is a dependent
        of the session, so systemd stops the unit when the session stops, and the
        run dies in the middle of a discrete-GPU power toggle with its cleanup
        handlers never given a chance to run - which is how a run came to leave
        the machine with no display manager and nothing left to start one
        (2026-12-11).  Ask systemd what is in effect instead of parsing unit
        files: drop-ins and defaults are already folded into the answer.
        """
        import re
        import subprocess

        unit = None
        for line in cgroup.splitlines():
            tail = line.rsplit(":", 1)[-1].strip()
            match = re.search(r"([^/\s]+\.(?:service|scope))/?$", tail)
            if match:
                unit = match.group(1)
        if not unit or unit.startswith("session-"):
            return True, "run is not inside a user unit that could depend on the session"

        try:
            result = subprocess.run(
                ["systemctl", "--user", "show", unit, "-p", "PartOf", "-p", "BindsTo"],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"could not inspect the run's own unit {unit}: {exc}"
        dependencies = " ".join((result.stdout or "").splitlines()).lower()
        if "graphical-session" in dependencies:
            return False, (
                f"{unit} is a dependent of the graphical session "
                "(PartOf=/BindsTo=graphical-session.target); stopping the display "
                "server would stop this run with it"
            )
        return True, f"{unit} does not depend on the graphical session"

    def _gpu_busy_result(self, item_id: str, holders: list[tuple[int, str]], reason: str) -> WorkflowResult:
        names = ", ".join(sorted({name for _, name in holders})) or "unknown process"
        skipped = {
            "reason": reason,
            "holders": [{"pid": pid, "name": name} for pid, name in holders],
            "display_stopped": getattr(self, "_display_stopped", False),
        }
        # A skip has to be reviewable too: the report line says only that the
        # dGPU was busy, and the reason plus who was holding it is the whole
        # difference between "this machine cannot run the test" and "the harness
        # forgot to arm something".
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_detection(item_id, "skip", skipped, step="gpu_busy")
            except Exception:
                pass
        return WorkflowResult(
            success=False,
            item_id=item_id,
            summary=f"dGPU in use by {names}: {reason}",
            data={
                "skipped": True,
                "reason": reason,
                "holders": [[pid, name] for pid, name in holders],
            },
        )

    def _restore_display(self) -> None:
        """Start the display server again if this workflow stopped it.

        Waiting for the *session*, not just the unit, is the point: a stopped
        display manager that comes back as a login screen is a running service
        with nothing to drive, and every GUI test after this one would then
        fail against a greeter with no hint of why.
        """
        if not getattr(self, "_display_stopped", False):
            return
        self._display_stopped = False
        item_id = getattr(self, "_display_stop_item", None)
        started = False
        try:
            from harness.reboot.helper import priv_dm

            started = priv_dm("start")
        except Exception:
            started = False

        time.sleep(_DISPLAY_SETTLE_SEC)
        import os
        import pwd

        user = os.environ.get("USER") or pwd.getpwuid(os.getuid()).pw_name
        session = False
        deadline = time.monotonic() + _SESSION_WAIT_SEC
        while time.monotonic() < deadline:
            try:
                from harness.reboot.session import graphical_session_up

                session = graphical_session_up(user)
            except Exception:
                session = False
            if session:
                break
            time.sleep(5)

        # A display manager that is running but has nobody logged in is not a
        # usable session, and after a discrete-GPU power toggle that is the
        # normal result: the full run of 2026-12-11 started gdm again, waited the
        # whole window, and got no session at all - it came back only after a
        # reboot, which is exactly what "Reboot to take effect" in the CLI's own
        # message means.  Restart the display manager once before concluding
        # anything, because a greeter that failed to autologin once often succeeds
        # on the next start, and a run that goes on to do GUI work needs this to be
        # true rather than hopeful.
        restarted = False
        if not session:
            try:
                from harness.reboot.helper import priv_dm

                restarted = priv_dm("restart")
            except Exception:
                restarted = False
            retry = time.monotonic() + _SESSION_WAIT_SEC // 2
            while time.monotonic() < retry:
                try:
                    from harness.reboot.session import graphical_session_up

                    session = graphical_session_up(user)
                except Exception:
                    session = False
                if session:
                    break
                time.sleep(5)
        print(
            f"[restore_display] dm start={started} restart={restarted} "
            f"graphical session for {user}={session}"
            + ("" if session else "  (needs a reboot; see docs/graphics-power-off.md)"),
            flush=True,
        )
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_detection(
                    item_id, "restore",
                    {
                        "display_manager_started": started,
                        "display_manager_restarted": restarted,
                        "graphical_session_up": session,
                        "needs_reboot": not session,
                        "user": user,
                        "waited_seconds": _DISPLAY_SETTLE_SEC + _SESSION_WAIT_SEC * 1.5,
                        "note": (
                            "a greeter counts as a running display manager but has "
                            "no session to drive, so later GUI tests need this to be "
                            "true; after a discrete-GPU power toggle the session "
                            "returns on the next reboot, not on dm start"
                        ),
                    },
                    step="display_session",
                )
            except Exception:
                pass

    @staticmethod
    def _power_state_matches(observed: object, expected: str) -> bool:
        """``power`` state comparison tolerant of the CLI's suffixes.

        ``system76-power graphics power`` answers ``on (discrete)`` on switchable
        machines, so a bare equality check would fail a toggle that worked.
        """
        text = str(observed or "").strip().lower()
        return text.split()[0] == expected if text.split() else False

    def set_graphics_power(self, state: str, item_id: str = "cli.graphics_power") -> WorkflowResult:
        if state == "off":
            blocked = self._make_dgpu_idle(item_id)
            if blocked is not None:
                return blocked
        handler = System76Power(
            test_id="system76_power.cli.graphics_power",
            item_id=item_id,
            phase="action",
            artifacts=self.artifacts,
        )
        from handlers.system76_power.system76_power import device_holders, discrete_gpu_state

        before = discrete_gpu_state()
        try:
            handler.set_graphics_power(state)
            time.sleep(10)
        except Exception as e:
            if self.artifacts is not None and item_id:
                try:
                    self.artifacts.save_text(item_id, "action", f"set:{state} error:{e}\n", step="set")
                except Exception:
                    pass
            self._record_gpu_diagnosis(item_id, state, before, device_holders(), str(e))
            raise
        p = handler.get_graphics_power()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "action", f"set:{state} got:{p}\n", step="set")
            except Exception:
                pass
        matches = self._power_state_matches(p, state)
        if not matches:
            # The command answered, and nothing changed: the same kind of
            # failure as a hang, and equally unexplained by the client.
            self._record_gpu_diagnosis(
                item_id, state, before, device_holders(),
                f"requested {state}, CLI reports {p!r}",
            )
        if state == "on":
            # The dGPU is back; only now is it safe to bring the session up.
            self._restore_display()
        return WorkflowResult(
            success=matches,
            item_id=item_id,
            summary=f"{state}->{p}",
            data={"power": p},
        )

    def _record_gpu_diagnosis(
        self, item_id: str, state: str, before: dict,
        holders: list[tuple[int, str]], problem: str,
    ) -> None:
        """Record what sysfs said before and after a dGPU power toggle.

        The CLI's own account of a failed toggle is empty. ``system76-power
        graphics power off`` unbinds the PCI function and removes the device,
        so when the driver refuses or blocks the client says nothing: a past run
        recorded four 300 s timeouts with no stdout and no stderr, and the
        machine only explains itself in sysfs. Before-and-after bind state,
        runtime-PM state, module refcounts and the holding processes are what
        turn a red row into a readable result.
        """
        if self.artifacts is None or not item_id:
            return
        try:
            from handlers.system76_power.system76_power import discrete_gpu_state, power_daemon_state

            self.artifacts.save_detection(
                item_id, "diagnose",
                {
                    "requested": state,
                    "problem": problem,
                    "holders": [{"pid": pid, "name": name} for pid, name in holders],
                    "daemon": power_daemon_state(),
                    "before": before,
                    "after": discrete_gpu_state(),
                },
                step=f"power_{state}",
            )
        except Exception:
            pass

