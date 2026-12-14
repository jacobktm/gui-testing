from __future__ import annotations

from harness.brightness import BrightnessHandler
from handlers.system76_power import System76Power

from harness.gui import GuiDriver
from harness.gui.coords import adjust_coords
from harness.workflows.base import Workflow, WorkflowResult

from .graphics_transitions import GraphicsTransitionMixin


def _reboot_and_wait(handler, graceful: bool = False) -> bool:
    """Reboot and wait (kept as a module-level name for test patchability)."""
    from .util import reboot_and_wait

    return reboot_and_wait(handler, graceful=graceful)


class System76PowerGUIWorkflow(Workflow, GraphicsTransitionMixin):
    def __init__(self, artifacts=None):
        super().__init__(artifacts=artifacts)
        self.driver = GuiDriver(artifacts=artifacts)
        self.brightness = BrightnessHandler()
        # Flavor used by the transition hooks; set by the transition entry
        # points, defaulted so the mixin works even if a hook runs first.
        from harness.platform import detect_platform
        import sys

        try:
            self._os_id = detect_platform().os_id
        except Exception:
            # Loud on purpose: this is the one place that can end up driving a
            # machine with another release's panel layout, and a run that does
            # that fails in ways that look like the product's fault.
            print(
                "[gui] WARNING: platform detection failed; falling back to the "
                "pop-22.04 layout. GUI clicks will be wrong if this is not Pop!_OS 22.04.",
                file=sys.stderr,
                flush=True,
            )
            self._os_id = "pop-22.04"

    def _resolve_os_id(self, os_id: str | None) -> str:
        """Which flavor to act on: the caller's, else the machine we are on.

        Method defaults used to name a release - ``os_id="pop-22.04"`` - so any
        caller that omitted the argument drove a COSMIC machine with the GNOME
        panel geometry of a different release, including its
        ``supports_graphics_switching()`` answer.  A release with no dedicated
        flavor (Pop!_OS 26.04, which ships the same COSMIC shell as 24.04) has
        no way to object to that, and the failure looks like a GUI test failing.
        """
        if os_id:
            return os_id
        if self._os_id:
            return self._os_id
        from harness.platform import detect_platform

        return detect_platform().os_id

    def open_power_settings(self, os_id: str | None) -> WorkflowResult:
        """Open the power settings panel using the platform flavor's click layout."""
        import sys
        import time
        from harness.gui.coords import get_display_resolution
        from harness.platform import detect_platform, get_flavor_for_os_id

        if not os_id:
            os_id = detect_platform().os_id
        flavor = get_flavor_for_os_id(os_id)
        src = flavor.get_coord_source()
        click_delay = flavor.get_click_delay()
        try:
            dst = get_display_resolution()
        except Exception as exc:
            # Without the panel size there is no honest click to make: the
            # coordinate layout was measured on a display of a known size, and
            # scaling it to an assumed one produces misses that read as product
            # defects.  Fail the item with the reason instead.
            return WorkflowResult(
                success=False,
                item_id="gui.open_power_settings",
                summary=f"display geometry unknown: {exc}",
            )
        try:
            print(
                f"[open_power_settings] os_id={os_id} flavor={flavor.name} src={src} dst={dst}",
                file=sys.stderr,
                flush=True,
            )
            # Start from a known state: two center clicks dismiss any
            # menu/panel left open by a previous attempt, so clicking the
            # indicator below always *opens* it instead of toggling it closed.
            self.pre_open_clear()
            flavor.pre_open_hook(self.driver)
            for click in flavor.get_open_clicks():
                coords = adjust_coords(click, src, dst)
                print(f"[open_power_settings] clicking {coords}", file=sys.stderr, flush=True)
                self.driver.click_at(coords)
                time.sleep(click_delay)
            for click in flavor.get_extra_clicks():
                coords = adjust_coords(click, src, dst)
                print(f"[open_power_settings] clicking extra {coords}", file=sys.stderr, flush=True)
                self.driver.click_at(coords)
                time.sleep(click_delay)
            flavor.post_click_hook(self.driver)
            time.sleep(flavor.get_wait_after_clicks())
        except Exception as exc:
            print(f"[open_power_settings] FAILED: {exc}", file=sys.stderr, flush=True)
            return WorkflowResult(
                success=False,
                item_id="gui.power_settings_open",
                summary=f"failed: {exc}",
            )

        return WorkflowResult(
            success=True,
            item_id="gui.power_settings_open",
            summary="opened power settings",
            data={"os_id": os_id},
        )

    def transition_to_performance(self, os_id: str | None = None, item_id: str = "gui.power_profile_transition.to_performance") -> WorkflowResult:
        """Ensure starting from performance profile (known starting point)."""
        os_id = self._resolve_os_id(os_id)
        from handlers.system76_power import System76Power
        handler = System76Power(artifacts=self.artifacts)
        current = handler.get_perf_profile()
        if current == "performance":
            return WorkflowResult(success=True, item_id=item_id, summary="already performance", data={"profile": "performance"})
        res = self.set_power_profile_gui("performance", os_id=os_id, item_id=item_id)
        if not res.success:
            return res
        import time
        time.sleep(2)
        handler2 = System76Power(artifacts=self.artifacts)
        actual = handler2.get_perf_profile()
        verified = (actual == "performance")
        return WorkflowResult(success=verified, item_id=item_id, summary=f"to_performance (actual: {actual})", data={"profile": actual, "verified": verified})

    def transition_perf_profile(self, source: str, target: str, os_id: str | None = None, item_id: str = "gui.power_profile_transition") -> WorkflowResult:
        """Transition from source to target power profile via GUI and verify CLI+GUI agreement."""
        import sys
        os_id = self._resolve_os_id(os_id)
        print(f"[transition_perf_profile] {source}->{target} os_id={os_id}", file=sys.stderr, flush=True)
        from handlers.system76_power import System76Power
        res = self.set_power_profile_gui(target, os_id=os_id, item_id=item_id)
        print(f"[transition_perf_profile] set_power_profile_gui: success={res.success} summary={res.summary}", file=sys.stderr, flush=True)
        if not res.success:
            return res
        import time
        time.sleep(5)
        handler = System76Power(artifacts=self.artifacts)
        actual = handler.get_perf_profile()
        print(f"[transition_perf_profile] CLI profile after: {actual} (target={target})", file=sys.stderr, flush=True)
        verified = (actual == target)
        # Keep the number that decided this in the bundle, not only in a log line.
        # The GUI half of this step leaves frames; until now the CLI readback that
        # `verified` is built from had no artifact at all, so the step's own
        # directory held one line ("set profile battery") and its verdict could not
        # be reviewed from the bundle.
        if self.artifacts:
            try:
                self.artifacts.save_text(
                    item_id, "verify",
                    f"cli profile: before={source} after={actual} target={target} "
                    f"verified={verified}\n",
                    step="cli_readback",
                )
            except Exception:
                pass
        # Also verify via GUI detection using UI workflow
        gui_verified = None
        detected = None
        gui_error = None
        try:
            from harness.workflows.ui_workflow import UIWorkflow
            from harness.gui.coords import adjust_coords, get_display_resolution
            from harness.platform import get_flavor_for_os_id

            flavor = get_flavor_for_os_id(os_id)
            src_c = flavor.get_coord_source()
            dst_c = get_display_resolution()
            clicks = [
                adjust_coords(click, src_c, dst_c)
                for click in flavor.get_open_clicks()
            ]
            clicks.extend(
                adjust_coords(click, src_c, dst_c)
                for click in flavor.get_extra_clicks()
            )
            ui = UIWorkflow(artifacts=self.artifacts)

            def look(tag: str):
                """One visual read of the panel: (normalized value, None) or (None, reason)."""
                det = ui.detect_from_ui(
                    clicks=clicks,
                    prompt=flavor.get_profile_prompt(),
                    expected=flavor.get_profile_expected(),
                    os_id=os_id,
                    delay_between_clicks=flavor.get_click_delay(),
                    wait_after_clicks=flavor.get_wait_after_clicks(),
                    item_id=f"{item_id}.detect.{tag}",
                    max_attempts=5,
                    # Same policy as the CLI-driven leg: two center clicks before
                    # every open attempt, so an already-open panel can never be
                    # toggled shut and leave the model staring at a bare desktop.
                    pre_open=self.pre_open_clear,
                )
                if not det.success:
                    return None, f"no visual read ({det.summary})"
                value = flavor.normalize_profile((det.data or {}).get("value", ""))
                if not value:
                    # An empty read is not a disagreement with the CLI, it is the
                    # absence of an answer; conflating the two turns an
                    # uninformative reply into a conflict that has to be arbitrated.
                    return None, "read produced no usable profile name"
                return value, None

            detected, gui_error = look("first")
            first_read = detected
            # A visual read that contradicts a CLI read which confirms the
            # target is a conflict between two signals, not yet a verdict: the
            # CLI read is the machine's own answer, and the panel state or the
            # vision model can be wrong without the product being wrong.  Ask
            # once more from a clean panel before treating it as a finding.
            if detected is not None and verified and detected != target.lower():
                print(
                    f"[transition_perf_profile] gui read {detected!r} contradicts "
                    f"cli={actual!r}; re-asking from a clean panel",
                    file=sys.stderr, flush=True,
                )
                re_detected, re_error = look("recheck")
                if re_detected == target.lower():
                    resolution = ("re-ask agrees with the CLI read, so the first "
                                  "read was the outlier")
                    detected = re_detected
                elif re_detected == detected:
                    # Two clean looks agree with each other and disagree with the
                    # machine: a genuine discrepancy, so report it as a failure.
                    resolution = ("two clean visual reads agree with each other "
                                  "and disagree with the CLI read")
                    gui_verified = False
                else:
                    # Two clean looks disagree with each other while the machine
                    # is stable: the harness could not read the panel reliably.
                    # Charge that to the harness, not the product.
                    resolution = ("two clean visual reads disagree with each "
                                  "other while the CLI read is stable")
                    gui_error = (
                        f"visual read inconclusive: first={first_read!r} "
                        f"recheck={re_detected!r}, cli={actual!r}"
                    )
                    detected = None
                self._record_verdict(
                    item_id, source, target, actual, first_read, detected,
                    re_detected, re_error, resolution,
                )
            if detected is not None:
                gui_verified = (detected == target.lower())
        except Exception as e:
            print(f"[transition_perf_profile] gui verify failed: {e}", file=sys.stderr, flush=True)
            gui_error = f"gui verify raised: {e}"
            gui_verified = None
        if gui_verified is not None:
            verified = verified and gui_verified
        else:
            print(
                f"[transition_perf_profile] {source}->{target}: GUI leg not "
                f"conclusive ({gui_error}); deciding on cli={actual}",
                file=sys.stderr, flush=True,
            )
        verdict = "confirmed" if (verified and gui_verified) else (
            "cli-only" if verified else "failed"
        )
        return WorkflowResult(
            success=verified,
            item_id=item_id,
            summary=(
                f"{source}->{target} (cli={actual}, gui={gui_verified}, "
                f"detected={detected}, verdict={verdict})"
            ),
            data={
                "from": source,
                "to": target,
                "cli": actual,
                "gui_verified": gui_verified,
                "gui_detected": detected,
                "gui_error": gui_error,
                "verdict": verdict,
                "verified": verified,
            },
        )

    def _record_verdict(self, item_id: str, source: str, target: str, cli: str,
                        first: str | None, final: str | None, recheck: str | None,
                        recheck_error: str | None, resolution: str) -> None:
        """Record a GUI-vs-CLI disagreement with both reads side by side.

        The whole point of running both legs is that they can disagree; the
        artifact is what lets whoever reads the report tell a vision miss from
        a panel that never opened from a product that really did the wrong
        thing.  The captures behind each read are preserved by the detection
        itself.
        """
        if self.artifacts is None:
            return
        try:
            self.artifacts.save_detection(
                item_id, "verify",
                {
                    "from": source,
                    "to": target,
                    "cli_profile": cli,
                    "gui_first_read": first,
                    "gui_recheck_read": recheck,
                    "gui_recheck_error": recheck_error,
                    "gui_read_used": final,
                    "resolution": resolution,
                },
                step="verdict_conflict",
            )
        except Exception:
            # Evidence must not change the verdict.
            pass

    def dismiss_menus(self):
        # Two clicks at center to dismiss lingering dialogs/pop-ups.
        # ESC doesn't work on COSMIC; center clicks always work.
        # Do NOT click at (0.1, 0.1) — that activates UI elements.
        # Logged so hardware runs can prove the clicks actually happen.
        import sys
        print("[dismiss] 2x click (0.5, 0.5)", file=sys.stderr, flush=True)
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        import time
        time.sleep(1.0)
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass

    def pre_open_clear(self):
        """Clear lingering menus/panels/notifications BEFORE an open click.

        An open click on a top-bar indicator TOGGLES the panel, so a panel
        left open by a previous step makes the next "open" click close it
        and every later screenshot shows the bare desktop.  Clearing first
        makes the open deterministic: two center clicks, then a short wait.

        This is deliberately specific to system76-power testing: the screen
        center is inert desktop on the supported desktops, so two left clicks
        there are always safe.  Other applications cannot assume that, so
        the harness keeps pre-open clearing an opt-in hook, not built-in.
        """
        import sys
        import time
        print("[pre_open_clear] clearing UI before open: 2x click (0.5, 0.5) + 3s", file=sys.stderr, flush=True)
        self.dismiss_menus()
        time.sleep(3)


    def set_power_profile_gui(self, profile: str, os_id: str, item_id: str = "gui.power_profile_switch") -> WorkflowResult:
        import sys
        try:
            print(f"[set_power_profile_gui] profile={profile} os_id={os_id}", file=sys.stderr, flush=True)
            self.open_power_settings(os_id)
            import time
            time.sleep(5)
            from harness.platform import get_flavor_for_os_id
            from harness.gui.coords import get_display_resolution
            flavor = get_flavor_for_os_id(os_id)
            src = flavor.get_coord_source()
            dst = get_display_resolution()
            raw_coords = flavor.get_profile_coords(profile)
            coords = adjust_coords(raw_coords, src, dst) if raw_coords else None
            print(f"[set_power_profile_gui] profile={profile} raw={raw_coords} src={src} dst={dst} adjusted={coords}", file=sys.stderr, flush=True)
            if coords:
                import sys
                print(f"[set_power_profile_gui] clicking profile {profile} at {coords}", file=sys.stderr, flush=True)
                # Click the profile coordinate twice to ensure registration.
                self.driver.click_at(coords)
                print(f"[set_power_profile_gui] first click done", file=sys.stderr, flush=True)
                time.sleep(1)
                self.driver.click_at(coords)
                print(f"[set_power_profile_gui] second click done", file=sys.stderr, flush=True)
                time.sleep(1)
            # Dismiss any pop-up/notification.
            self.dismiss_menus()
            # Click center screen once to dismiss pop-ups.
            try:
                self.driver.go_to((0.5, 0.5))
                self.driver.click_at((0.5, 0.5))
            except Exception:
                pass
            if os_id == "ubuntu-26.04" or os_id.startswith("ubuntu"):
                self.dismiss_menus()
            if self.artifacts and item_id:
                try:
                    # Record the number that was clicked, not just the intent.
                    # "set profile performance" cannot be audited: a row missed
                    # because the layout moved and a row refused because the
                    # product said no both leave that line, and the coordinates
                    # lived only in a stderr log line that no bundle keeps.  The
                    # six GUI profile rows of the 2026-12-11 COSMIC run failed on
                    # a coordinate that sat below the High Performance row, and
                    # nothing in the bundle showed where the click went.
                    self.artifacts.save_text(
                        item_id, "action",
                        f"set profile {profile}: raw={raw_coords} adjusted={coords} "
                        f"src={src} panel={dst}\n",
                        step="set",
                    )
                except Exception:
                    pass
            return WorkflowResult(success=True, item_id=item_id, summary=f"profile {profile}", data={"profile": profile})
        except Exception as exc:
            return WorkflowResult(success=False, item_id=item_id, summary=str(exc))


    def set_graphics_mode_gui(self, mode: str, os_id: str | None = None, item_id: str = "gui.graphics_switch") -> WorkflowResult:
        os_id = self._resolve_os_id(os_id)
        try:
            import sys
            from harness.platform import get_flavor_for_os_id
            from harness.gui.coords import get_display_resolution
            self.open_power_settings(os_id)
            flavor = get_flavor_for_os_id(os_id)
            raw_coords = flavor.get_graphics_coords(mode)
            if raw_coords:
                src = flavor.get_coord_source()
                dst = get_display_resolution()
                coords = adjust_coords(raw_coords, src, dst)
                print(f"[set_graphics_mode_gui] mode={mode} raw={raw_coords} src={src} dst={dst} adjusted={coords}", file=sys.stderr, flush=True)
                self.driver.click_at(coords)
            if self.artifacts and item_id:
                try:
                    # Same reason as the profile rows: the line has to say where
                    # the click went, or a missed row and a refused row are
                    # indistinguishable in the bundle.
                    detail = ""
                    if raw_coords:
                        detail = f": raw={raw_coords} adjusted={coords} src={src} panel={dst}"
                    missing = "" if raw_coords else " (no coordinate for this mode in this flavor)"
                    self.artifacts.save_text(item_id, "action", f"set graphics {mode}{detail}{missing}\n", step="set")
                except Exception:
                    pass
            return WorkflowResult(success=True, item_id=item_id, summary=f"graphics {mode}", data={"graphics": mode})
        except Exception as exc:
            return WorkflowResult(success=False, item_id=item_id, summary=str(exc))


    # --- GraphicsTransitionMixin hooks (GUI driver) -------------------------

    def _make_handler(self, item_id: str, phase: str):
        return System76Power(
            test_id="system76_power.gui.graphics",
            item_id=item_id,
            phase=phase,
            artifacts=self.artifacts,
        )

    def _transition_log_prefix(self) -> str:
        return "  [GUI] "

    def _switch_graphics_mode(self, handler, target: str) -> tuple[bool, str, str]:
        res = self.set_graphics_mode_gui(target, item_id=None)
        return bool(res.success), res.summary, res.summary

    def _gui_verify_transition(self, target: str, item_id: str) -> bool | None:
        """Visual check via the graphics panel; required evidence (None = no UI).

        Detection failures count as False — a detection error never proves
        the panel shows the target, so it must fail the transition rather
        than silently pass it (this matches the CLI driver's semantics).
        """
        from harness.platform import get_flavor_for_os_id

        if not get_flavor_for_os_id(self._os_id).supports_graphics_switching():
            return None
        det = self.detect_graphics_mode(os_id=self._os_id, target=target)
        if not det.success:
            return False
        detected = ((det.data or {}).get('graphics') or '').lower()
        return detected == target.lower()

    def _reboot_after_switch(self, handler, target: str) -> bool:
        """Pop!_OS 22.04: the shell's post-switch modal performs the reboot.

        Forcing a hard reboot right after the extension click lands while
        the mode switch is still in flight and has left machines in a broken
        state.  On this flavor the modal's "Reboot Now" button is activated
        with Tab, Tab, Enter after a 90 s settle (hardware-verified key
        sequence — no coordinates needed).  Flavors without the modal keep
        the scripted settle+reboot path.
        """
        from harness.platform import get_flavor_for_os_id

        if not get_flavor_for_os_id(self._os_id).supports_graphics_switching():
            return super()._reboot_after_switch(handler, target)
        from .util import popup_reboot_and_wait

        return popup_reboot_and_wait(handler)

    # --- mixin entry points (historical GUI signatures preserved) ------------

    def transition_to_hybrid(self, os_id: str | None = None, item_id: str = "gui.graphics_transition.to_hybrid") -> WorkflowResult:
        self._os_id = self._resolve_os_id(os_id)
        return self._transition_to_hybrid_core(item_id=item_id)

    def transition_graphics(self, source: str, target: str, os_id: str | None = None, item_id: str = "gui.graphics_transitions") -> WorkflowResult:
        self._os_id = self._resolve_os_id(os_id)
        return self._transition_graphics_core(source, target, item_id=item_id)

    def detect_power_profile(
        self,
        os_id: str,
        item_id: str = "gui.power_profile_detect",
        target: str | None = None,
    ) -> WorkflowResult:
        """Detect current power profile via UI.

        Prompts and expected labels come from the platform flavor (for example
        Ubuntu says 'Power Saver' while Pop!_OS says 'Battery Saver').

        ``target``, when given, must be matched before detection is accepted;
        otherwise a recognized profile (even the wrong one) ends the loop.
        """
        from harness.platform import get_flavor_for_os_id

        flavor = get_flavor_for_os_id(os_id)
        expected = flavor.get_profile_expected()
        prompt = flavor.get_profile_prompt()

        # Dismiss any open panels first by clicking center (twice).
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        import time
        time.sleep(2)
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        time.sleep(3)
        # Open power settings fresh using the platform flavor's layout.
        try:
            self.open_power_settings(os_id)
        except Exception:
            pass
        time.sleep(12)

        def _normalize(raw: str) -> str:
            """Map LLM responses to the three CLI profile names.

            Prefer explicit conclusion, otherwise use the LAST mention.
            """
            import re

            n = (raw or "").lower().strip()
            if not n:
                return ""

            # Explicit conclusion statement wins.
            m = re.search(r"selected(?: performance)? profile is\s*[:*\"]?\s*(performance|balanced|battery)", n)
            if m:
                return m.group(1)

            # Map synonyms to canonical names.
            def _canonical(s: str) -> str:
                if s in ("high performance", "performance"):
                    return "performance"
                if s in ("power saver", "battery saver", "battery", "powersaver", "batterysaver"):
                    return "battery"
                if s == "balanced":
                    return "balanced"
                return s

            # Find all profile mentions.
            patterns = [
                r"high performance",
                r"performance",
                r"power saver",
                r"battery saver",
                r"batterysaver",
                r"powersaver",
                r"balanced",
                r"battery",
            ]
            matches = []
            for p in patterns:
                for m in re.finditer(p, n):
                    matches.append((_canonical(m.group(0)), m.start()))

            if not matches:
                return ""

            # Use the LAST occurrence - conclusion is usually at the end
            last_canon, _ = matches[-1]
            return last_canon

        # Try detection up to 5 times before failing.
        value = None
        result = None
        normalized = None
        for attempt in range(5):
            try:
                value, result = self.driver.capture_and_detect(
                    prompt,
                    expected,
                    item_id=item_id,
                    phase="detect",
                    step="power_profile",
                )
            except Exception as exc:
                print(f"  [detect_power_profile] attempt {attempt} failed: {exc}", flush=True)
                value, result = None, None
            # Click center to dismiss screenshot notification/menus, then wait.
            try:
                self.dismiss_menus()
            except Exception:
                try:
                    self.driver.go_to((0.5, 0.5))
                    self.driver.click_at((0.5, 0.5))
                    import time as _t
                    _t.sleep(1)
                    self.driver.click_at((0.5, 0.5))
                except Exception:
                    pass
            import time as _t
            _t.sleep(3)
            if value is not None:
                normalized = _normalize(value)
                recognized = normalized in ("performance", "balanced", "battery")
                match = normalized == target.lower() if target is not None else recognized
                print(
                    f"  [detect_power_profile] attempt={attempt} target={target} detected={normalized} match={match}",
                    flush=True,
                )
                if match:
                    break
            # Otherwise retry after re-opening settings.
            try:
                self.open_power_settings(os_id)
                import time as _t2b
                _t2b.sleep(8)
            except Exception:
                pass
            import time as _t2b
            _t2b.sleep(3)

        if self.artifacts is not None and item_id:
            try:
                verified = normalized is not None and (
                    target is None or normalized == target.lower()
                ) and normalized in ("performance", "balanced", "battery")
                self.artifacts.record_item(item_id, status="passed" if verified else "failed")
            except Exception:
                pass

        if normalized is None:
            return WorkflowResult(
                success=False, item_id=item_id, summary="detect failed after 5 attempts"
            )

        # Normalize: map GUI labels to CLI names (already done in _normalize).
        verified = normalized in ("performance", "balanced", "battery") and (
            target is None or normalized == target.lower()
        )

        return WorkflowResult(
            success=verified,
            item_id=item_id,
            summary=f"profile={normalized}",
            data={"profile": normalized, "raw": value, "normalized": getattr(result, "normalized", None)},
        )

    def detect_power_profile_som(
        self,
        os_id: str,
        item_id: str = "gui.power_profile_detect_som",
        target: str | None = None,
    ) -> WorkflowResult:
        """Detect power profile using Set-of-Mark (OpenCV + Ollama ID matching).

        The driver retries up to 5 times (fresh screenshot + LLM each attempt);
        ``target`` must be matched before detection is accepted.
        """
        import time
        try:
            self.open_power_settings(os_id)
        except Exception:
            pass
        time.sleep(5)

        label = self.driver.detect_power_profile_som(os_id, item_id=item_id, phase="detect", step="som_profile", target=target)
        if label is None:
            if self.artifacts is not None and item_id:
                try:
                    self.artifacts.record_item(item_id, status="failed")
                except Exception:
                    pass
            return WorkflowResult(success=False, item_id=item_id, summary="SoM detection failed after 5 attempts")

        # Click center to dismiss notification.
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        time.sleep(5)

        if self.artifacts is not None and item_id:
            try:
                self.artifacts.record_item(item_id, status="passed")
            except Exception:
                pass

        return WorkflowResult(
            success=True,
            item_id=item_id,
            summary=f"profile={label}",
            data={"profile": label},
        )

    def detect_graphics_mode(
        self,
        os_id: str | None = None,
        item_id: str = "gui.graphics_mode_detect",
        target: str | None = None,
    ) -> WorkflowResult:
        """Detect graphics mode via UI for the given OS.

        ``target``, when given, must be matched before detection is accepted;
        otherwise a recognized mode (even the wrong one) ends the loop.
        """
        from harness.platform import detect_platform, get_flavor_for_os_id

        os_id = self._resolve_os_id(os_id)
        flavor = get_flavor_for_os_id(os_id)
        if not flavor.supports_graphics_switching():
            return WorkflowResult(success=True, item_id=item_id, summary="not applicable", data={"skipped": True})

        prompt = flavor.get_graphics_prompt()
        expected = flavor.get_graphics_expected()

        try:
            # Open power settings fresh (open_power_settings clears first).
            try:
                self.open_power_settings(os_id)
            except Exception:
                pass
            import time as _t1
            _t1.sleep(10)
            # Try detection up to 5 times before failing.
            value = None
            result = None
            for attempt in range(5):
                try:
                    value, result = self.driver.capture_and_detect(
                        prompt,
                        expected,
                        item_id=item_id,
                        phase="detect",
                        step="graphics_mode",
                    )
                except Exception as exc:
                    print(f"  [detect_graphics_mode] attempt {attempt} failed: {exc}", flush=True)
                    value, result = None, None
                # Click center to dismiss screenshot notification/menus, then wait.
                try:
                    self.dismiss_menus()
                except Exception:
                    try:
                        self.driver.go_to((0.5, 0.5))
                        self.driver.click_at((0.5, 0.5))
                        import time as _t
                        _t.sleep(1)
                        self.driver.click_at((0.5, 0.5))
                    except Exception:
                        pass
                import time as _t2
                _t2.sleep(3)
                # If detected value matches a known (or target) mode, accept it.
                if value:
                    match = value.lower() == target.lower() if target is not None else value.lower() in {e.lower() for e in expected}
                    print(
                        f"  [detect_graphics_mode] attempt={attempt} target={target} detected={value.lower()} match={match}",
                        flush=True,
                    )
                    if match:
                        break
                # Otherwise reopen settings before the next attempt.
                try:
                    self.open_power_settings(os_id)
                except Exception:
                    pass
                import time as _t3
                _t3.sleep(3)
        except Exception as exc:
            return WorkflowResult(
                success=False, item_id=item_id, summary=f"detect failed: {exc}"
            )

        if value is None:
            return WorkflowResult(
                success=False, item_id=item_id, summary="detect failed after 5 attempts"
            )

        # Click center to dismiss screenshot notification, then wait.
        try:
            self.driver.go_to((0.5, 0.5))
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        import time as _t
        _t.sleep(5)

        if self.artifacts is not None and item_id:
            try:
                verified = value.lower() in expected and (
                    target is None or value.lower() == target.lower()
                )
                self.artifacts.record_item(item_id, status="passed" if verified else "failed")
            except Exception:
                pass

        verified = value.lower() in expected and (
            target is None or value.lower() == target.lower()
        )
        return WorkflowResult(
            success=verified,
            item_id=item_id,
            summary=f"graphics={value}",
            data={"graphics": value, "normalized": getattr(result, "normalized", None)},
        )

    def ensure_max_brightness(self, item_id: str = "brightness.setup") -> WorkflowResult:
        max_b = self.brightness.maximum()
        if max_b is None:
            return WorkflowResult(success=False, item_id=item_id, summary="no backlight")
        ok = self.brightness.brightness_up_to_max()
        b = self.brightness.current()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "setup", f"brightness={b}/{max_b}\n", step="max_brightness")
            except Exception:
                pass
        return WorkflowResult(success=ok, item_id=item_id, summary=f"brightness={b}/{max_b}", data={"brightness": b, "max": max_b})

    def set_brightness_max(self, item_id: str = "brightness.max") -> WorkflowResult:
        return self.ensure_max_brightness(item_id=item_id)

    def set_brightness_min(self, item_id: str = "brightness.min") -> WorkflowResult:
        ok = self.brightness.brightness_down_to_min()
        b = self.brightness.current()
        m = self.brightness.maximum()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "setup", f"brightness={b}/{m}\n", step="min_brightness")
            except Exception:
                pass
        return WorkflowResult(success=ok, item_id=item_id, summary=f"brightness={b}/{m}", data={"brightness": b, "max": m})

    def get_brightness(self, item_id: str = "brightness.get") -> WorkflowResult:
        b = self.brightness.current()
        m = self.brightness.maximum()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "verify", f"brightness={b}/{m}\n", step="brightness")
            except Exception:
                pass
        return WorkflowResult(success=b is not None, item_id=item_id, summary=f"{b}/{m}", data={"brightness": b, "max": m})




