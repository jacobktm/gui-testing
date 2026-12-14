import os

import pytest

from harness.brightness import BrightnessHandler
from handlers.system76_power import System76Power


def _settle_and_sample(handler, seconds: float = 12.0, interval: float = 1.5):
    """Watch the backlight for a while instead of glancing at it once.

    The daemon's brightness change is not instantaneous, and one read a few
    seconds after a profile switch cannot tell "the daemon set a new level" from
    "the daemon has not finished yet".  The run of 2026-12-11 showed the cost: a
    check that had passed for days read 1 -> 8, which is either a real answer or
    a race, and the artifact could not tell them apart because it held one
    number.

    Returns ``(elapsed, value)`` pairs.  Callers assert on the last one - the
    settled value, which is the stricter choice for "does not change" and no
    weaker for "drops to" - and save the whole trajectory, so the shape of the
    change survives as evidence.
    """
    import time

    samples = []
    started = time.monotonic()
    while True:
        elapsed = time.monotonic() - started
        samples.append((round(elapsed, 1), handler.current()))
        if elapsed >= seconds:
            return samples
        time.sleep(interval)


def _trajectory(samples, max_b) -> str:
    """Render samples as one line, e.g. ``0.0s=1 1.5s=1 ... 12.0s=8 (max=19)``."""
    return " ".join(f"{t}s={v}" for t, v in samples) + f" (max={max_b})"


class TestBrightness:
    def test_brightness_balanced_max(self, artifacts):
        b = BrightnessHandler()
        s = System76Power(artifacts=artifacts)
        max_b = b.maximum()
        if max_b is None:
            pytest.skip("no backlight")
        # Start from performance so the switch to balanced triggers the drop.
        s.switch_perf_profile("performance")
        import time; time.sleep(1)
        b.brightness_up_to_max()
        # Record and require the starting point.  The assertion below is "the
        # switch to balanced lowers the backlight", and it is only that if the
        # backlight was high when the switch happened: without this, a silently
        # failed brightness_up_to_max() leaves the level already low and the test
        # passes having demonstrated nothing.  The run of 2026-12-11 recorded
        # only the after value (7/19), which cannot be audited either way.
        at_max = b.current()
        if at_max is None or max_b is None or at_max < max_b * 0.9:
            if artifacts:
                try:
                    artifacts.save_text(
                        "brightness.balanced_max", "verify",
                        f"precondition failed: backlight={at_max}/{max_b} after setting maximum\n",
                        step="check",
                    )
                except Exception:
                    pass
            pytest.fail(
                f"backlight is not at maximum ({at_max}/{max_b}) before the profile switch, "
                f"so reaching <= 60% afterwards would prove nothing: the drop cannot be "
                f"attributed to the switch"
            )
        s.switch_perf_profile("balanced")
        samples = _settle_and_sample(b)
        cur = samples[-1][1]
        if artifacts:
            try:
                artifacts.save_text(
                    "brightness.balanced_max", "verify",
                    f"before={at_max} after={cur}/{max_b} ({(cur/max_b*100):.0f}%)\ntrajectory: {_trajectory(samples, max_b)}\n",
                    step="check",
                )
            except Exception:
                pass
        # Should drop to ~50% when going to balanced from max.
        # Percentage matters more than raw value (max varies by system).
        pct = (cur / max_b * 100) if max_b else 0
        assert cur is not None, f"brightness={cur}/{max_b}"
        assert pct <= 60, (
            f"brightness={cur}/{max_b} ({pct:.0f}%, expected <= 60%); "
            f"trajectory: {_trajectory(samples, max_b)}"
        )

    def test_brightness_battery_max(self, artifacts):
        b = BrightnessHandler()
        s = System76Power(artifacts=artifacts)
        max_b = b.maximum()
        if max_b is None:
            pytest.skip("no backlight")
        # Start from performance so the switch to battery triggers the drop.
        s.switch_perf_profile("performance")
        import time; time.sleep(1)
        b.brightness_up_to_max()
        # Same precondition as balanced_max: the level has to be high when the
        # switch to battery happens, or "<= 20% after" is satisfied by a backlight
        # that was already at the floor and the item proves nothing.
        at_max = b.current()
        if at_max is None or max_b is None or at_max < max_b * 0.9:
            if artifacts:
                try:
                    artifacts.save_text(
                        "brightness.battery_max", "verify",
                        f"precondition failed: backlight={at_max}/{max_b} after setting maximum\n",
                        step="check",
                    )
                except Exception:
                    pass
            pytest.fail(
                f"backlight is not at maximum ({at_max}/{max_b}) before the profile switch, "
                f"so reaching <= 20% afterwards would prove nothing: the drop cannot be "
                f"attributed to the switch"
            )
        s.switch_perf_profile("battery")
        samples = _settle_and_sample(b)
        cur = samples[-1][1]
        if artifacts:
            try:
                artifacts.save_text(
                    "brightness.battery_max", "verify",
                    f"before={at_max} after={cur}/{max_b} ({(cur/max_b*100):.0f}%)\ntrajectory: {_trajectory(samples, max_b)}\n",
                    step="check",
                )
            except Exception:
                pass
        pct = (cur / max_b * 100) if max_b else 0
        assert cur is not None, f"brightness={cur}/{max_b}"
        assert pct <= 20, (
            f"brightness={cur}/{max_b} ({pct:.0f}%, expected <= 20%); "
            f"trajectory: {_trajectory(samples, max_b)}"
        )

    def test_brightness_balanced_min(self, artifacts):
        b = BrightnessHandler()
        s = System76Power(artifacts=artifacts)
        max_b = b.maximum()
        if max_b is None:
            pytest.skip("no backlight")
        # Start from performance so switching to balanced is a real transition.
        s.switch_perf_profile("performance")
        import time; time.sleep(1)
        b.brightness_down_to_min()
        import time
        time.sleep(1)
        # Verify true minimum: press down a few more times.
        from harness.dotool import brightness_down
        for _ in range(5):
            brightness_down()
            time.sleep(0.3)
        before = b.current()
        max_b = b.maximum()
        import sys
        print(f"DEBUG balanced_min: before={before} max={max_b}", file=sys.stderr, flush=True)
        s.switch_perf_profile("balanced")
        samples = _settle_and_sample(b)
        cur = samples[-1][1]
        print(f"DEBUG balanced_min: after={cur} {_trajectory(samples, max_b)}", file=sys.stderr, flush=True)
        if artifacts:
            try:
                artifacts.save_text(
                    "brightness.balanced_min", "verify",
                    f"before={before} after={cur}/{max_b}\ntrajectory: {_trajectory(samples, max_b)}\n",
                    step="check",
                )
            except Exception:
                pass
        # Daemon should not change brightness when already at min.
        # Use tolerance for EC backlights with coarse steps.
        tolerance = max(1, (max_b or 100) // 20)
        assert cur is not None and before is not None, f"no backlight reading: before={before} samples={samples}"
        assert abs(cur - before) <= tolerance, (
            f"brightness changed: before={before} after={cur} (tolerance={tolerance}); "
            f"trajectory: {_trajectory(samples, max_b)}"
        )


    @pytest.mark.reboot
    def test_brightness_preserved_across_reboot(self, artifacts):
        """System restart: screen brightness should be the same as before."""
        import subprocess
        # Debug: show system76-power profile output
        r = subprocess.run(["system76-power", "profile"], capture_output=True, text=True, timeout=10)
        print(f"DEBUG profile rc={r.returncode}", flush=True)
        for line in r.stdout.splitlines():
            print(f"DEBUG   {line}", flush=True)
        print(f"DEBUG stderr={r.stderr.strip()}", flush=True)

        from workflows.system76_power import System76PowerCLIWorkflow

        wf = System76PowerCLIWorkflow(artifacts=artifacts)
        res = wf.check_brightness_after_reboot()
        print(f"DEBUG result: success={res.success} summary={res.summary}", flush=True)
        if not res.success:
            pytest.fail(res.summary)


    def test_brightness_daemon_restart(self, artifacts):
        """Daemon restart: brightness should not change when daemon defaults to balanced.

Applies to both GNOME and COSMIC desktops.
"""
        b = BrightnessHandler()
        s = System76Power(artifacts=artifacts)
        max_b = b.maximum()
        if max_b is None:
            pytest.skip("no backlight")
        b.brightness_up_to_max()
        before = b.current()
        assert before is not None
        ok = s.restart_daemon()
        if not ok:
            import subprocess
            r = subprocess.run(["sudo", "-n", "systemctl", "restart", "com.system76.PowerDaemon.service"], capture_output=True, text=True, timeout=10)
            print(f"DEBUG restart rc={r.returncode} stderr={r.stderr.strip()}", flush=True)
            pytest.skip("could not restart daemon (sudo required)")
        # Give daemon a moment to settle
        import time
        time.sleep(2)
        after = b.current()
        if artifacts:
            try:
                artifacts.save_text("brightness.daemon_restart", "verify", f"before={before} after={after}/{max_b}\n", step="check")
            except Exception:
                pass
        assert after is not None
        assert abs(after - before) <= max(1, max_b // 20)
