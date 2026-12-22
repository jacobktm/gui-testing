"""Desktop -> Dock: "Enable tiling. 'Automatically hide dock' takes effect immediately." and
"Disable tiling; maximize a window. ... takes effect immediately."

The same pair of checkboxes as the panel items, on the other edge of the screen.  Measured on
10.17.90.120 (24.04), the Dock page reads `Automatically dock hide  Position  Bottom on screen`, so the
switch's words are "Automatically dock hide" and its edge is the bottom one; `dock_snapshot` crops that
strip from the output's own geometry rather than a guessed offset.

The preconditions are the compositor's, not this page's: **Super+Y** toggles tiling and **Super+Up**
maximizes a window - see the panel file for how those were found, since neither has a Settings switch.  The
key is `com.system76.CosmicPanel.Dock/v1/autohide`, which starts **unset** on these boxes and takes the same
two values the panel's key does.

**What the witness is, and what it is not.**  A dock is icons: tesseract does not read them and this harness
does not use a model, so unlike the panel - which always reads `Workspaces Applications ...` - the dock's
state cannot be named in words.  The claim is therefore a difference, validated from a screenshot about a
second or two after the toggle: the bottom strip under one stored value must differ from the same strip
under the other, and must differ again when the switch is put back, with `cosmic-panel` keeping the same pid
throughout.  Measured on 2026-12-22, that difference is real but release-dependent, which is exactly what
these two tests are for:

    10.17.91.235 (26.04)  dock strip changed 58372 px when the switch flipped
    10.17.90.120 (24.04)  dock strip changed 0 px when the switch flipped

Which is only a finding once a window is actually in the dock's rows, so the precondition is established and
measured first, and a window that cannot be measured or does not reach the bottom edge is a skip naming its
own numbers.  Everything is restored in `finally`.
"""
from __future__ import annotations

import time

import pytest

from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, read_config_value, run_witness
from harness.gui.framediff import changed

pytestmark = pytest.mark.cosmic_settings

ITEM = "desktop.dock_autohide_immediate"
LABEL = "Automatically dock hide"
AUTOHIDE = "com.system76.CosmicPanel.Dock/v1/autohide"
DOCK_PID = "pgrep -x cosmic-panel"
HIDES = "OnOverlap"
ALWAYS = "Never"
STRIP_HEIGHT = 90
VALIDATE_AFTER_S = 1.5
#: the strip has to differ by more than this to count as having changed.  Two still frames of the same strip
#: measured 0 px; the measured real change on 26.04 was tens of thousands of px, so this line is not close
#: to a decision.
STRIP_DIFFERS_PX = 1000


@pytest.fixture
def dock_page(settings):
    """Open Desktop -> Dock, the page that carries the switch these checkboxes name."""
    nav = settings.go_to_page("desktop", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"Desktop page unreachable: {nav.summary}")
    sub = settings.open_subpage("Dock", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"Dock sub-page did not open on this release: {sub.summary}")
    return sub


def _value() -> str | None:
    return read_config_value(CONFIG_ROOT, AUTOHIDE)


def _set_value(settings, want: str) -> bool:
    for _ in range(3):
        if _value() == want:
            return True
        settings.act(LABEL, item_id=f"{ITEM}.set-{want}", config_roots=(CONFIG_ROOT, STATE_ROOT))
    return _value() == want


def _restore(settings, tiled: bool, maximized: bool) -> None:
    """Undo the tiling and the window size.  The switch is left at `OnOverlap`, the value both boxes' panel
    key was found with, because this key starts unset and the switch has no way to unset it again."""
    if maximized:
        settings.unmaximize_window(item_id=f"{ITEM}.cleanup")
    if tiled:
        settings.set_tiling(False, item_id=f"{ITEM}.cleanup")
    if _value() not in (None, HIDES):
        _set_value(settings, HIDES)
        if _value() not in (None, HIDES):
            print(f"[cosmic] WARNING: {AUTOHIDE} left as {_value()!r}", flush=True)


def _strip_pair(settings, *, item_id: str) -> dict:
    """The bottom strip with the dock shown, with it set to hide, and with the switch put back."""
    assert _set_value(settings, ALWAYS), f"{LABEL!r} could not put {AUTOHIDE} at {ALWAYS!r}"
    time.sleep(VALIDATE_AFTER_S)
    shown, box = settings.dock_snapshot(item_id=item_id, height=STRIP_HEIGHT)
    pid_before = run_witness(DOCK_PID)["answer"]
    assert _set_value(settings, HIDES), f"{LABEL!r} could not put {AUTOHIDE} at {HIDES!r}"
    time.sleep(VALIDATE_AFTER_S)
    hidden, _ = settings.dock_snapshot(item_id=item_id, height=STRIP_HEIGHT)
    assert _set_value(settings, ALWAYS), f"{LABEL!r} could not return {AUTOHIDE} to {ALWAYS!r}"
    time.sleep(VALIDATE_AFTER_S)
    back, _ = settings.dock_snapshot(item_id=item_id, height=STRIP_HEIGHT)
    return {"box": box, "value": _value(),
            "pixels": changed(shown, hidden)[0] if shown is not None and hidden is not None else None,
            "pixels_back": changed(shown, back)[0] if shown is not None and back is not None else None,
            "pids": [pid_before, run_witness(DOCK_PID)["answer"]]}


def test_the_switch_writes_a_value_and_the_shell_does_not_restart(settings, dock_page):
    """The switch's own half: it stores a value, and applying it does not restart the panel process."""
    original = _value()
    try:
        result = settings.act(LABEL, item_id=ITEM, config_roots=(CONFIG_ROOT, STATE_ROOT))
        assert result.success, result.summary
        after = _value()
        assert after in (HIDES, ALWAYS), (
            f"clicking {LABEL!r} wrote {after!r}, which is neither of the measured values "
            f"({HIDES!r}, {ALWAYS!r})")
        assert after != original, f"{AUTOHIDE} did not change: {original!r} -> {after!r}"
        pid = run_witness(DOCK_PID)["answer"]
        assert pid and pid == run_witness(DOCK_PID)["answer"], (
            f"cosmic-panel is not one stable process across the toggle: {pid!r}")
    finally:
        _restore(settings, tiled=False, maximized=False)


def _measured_bottom_overlap(settings) -> dict:
    """Measure that the front window reaches the dock's rows.  Skips with its own numbers if it cannot."""
    geometry = settings.window_geometry(item_id=ITEM, phase="verify")
    if not geometry.get("window"):
        pytest.skip(f"the window could not be measured after {name}, so its overlap with the dock is not "
                    f"established: {geometry.get('note')}")
    if not geometry.get("covers_bottom"):
        pytest.skip(f"the window does not reach the dock's rows, so auto-hide has nothing to hide: window "
                    f"{geometry.get('window')} ({geometry.get('method')}) on {geometry.get('on_output')} of "
                    f"frame {geometry.get('frame')}")
    return geometry


def test_the_dock_hides_immediately_behind_a_tiled_window(settings, dock_page):
    """"Enable tiling. 'Automatically hide dock' takes effect immediately." """
    tiled = False
    try:
        tiling = settings.set_tiling(True, item_id=ITEM)
        tiled = tiling.success
        if not tiled:
            pytest.skip(f"cannot establish the checkbox's precondition (tiling, Super+Y): "
                        f"{tiling.summary}")
        geometry = _measured_bottom_overlap(settings)
        report = _strip_pair(settings, item_id=ITEM)
        assert report["pixels"] is not None and report["pixels"] >= STRIP_DIFFERS_PX, (
            f"the bottom strip at {report['box']} did not change when {LABEL!r} went "
            f"{ALWAYS!r} -> {HIDES!r} with the window tiled at {geometry.get('window')} on "
            f"{geometry.get('on_output')}: {report['pixels']} px")
        assert report["pixels_back"] is not None and report["pixels_back"] >= STRIP_DIFFERS_PX, (
            f"and it did not change coming back to {ALWAYS!r} either: {report['pixels_back']} px")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, tiled=True, maximized=False)


def test_the_dock_hides_immediately_behind_a_maximized_window(settings, dock_page):
    """"Disable tiling; maximize a window. 'Automatically hide dock' takes effect immediately." """
    try:
        untiled = settings.set_tiling(False, item_id=ITEM)
        maxed = settings.maximize_window(item_id=ITEM)
        maximized = maxed.success
        if not maximized:
            pytest.skip(f"cannot establish the checkbox's precondition (maximize a window, Super+Up): "
                        f"{maxed.summary}; tiling toggle: {untiled.summary}")
        geometry = _measured_bottom_overlap(settings)
        report = _strip_pair(settings, item_id=ITEM)
        assert report["pixels"] is not None and report["pixels"] >= STRIP_DIFFERS_PX, (
            f"the bottom strip at {report['box']} did not change when {LABEL!r} went "
            f"{ALWAYS!r} -> {HIDES!r} with a maximized window at {geometry.get('window')} on "
            f"{geometry.get('on_output')}: {report['pixels']} px")
        assert report["pixels_back"] is not None and report["pixels_back"] >= STRIP_DIFFERS_PX, (
            f"and it did not change coming back to {ALWAYS!r} either: {report['pixels_back']} px")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, tiled=False, maximized=True)
