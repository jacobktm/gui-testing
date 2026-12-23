"""Desktop -> Dock: "Enable tiling. 'Automatically hide dock' takes effect immediately." and
"Disable tiling; maximize a window. ... takes effect immediately."

The same two checkboxes as the panel items, on the bottom edge.  Measured on 10.17.90.120 (24.04), the page
reads `Automatically dock hide  Position  Bottom on screen`, the key is
`com.system76.CosmicPanel.Dock/v1/autohide`, and it takes the same two values the panel's key does - with the
same default, off (`Never`), which the `autohide_off` fixture puts both switches into before these tests run
and restores afterwards.

**Why the window state has to exist before the click.**  The dock cannot be verified at all unless something
is in its rows, so the window state comes first - tiling on with **Super+Y**, or a maximized window with
**Super+M** after tiling is turned off - and only then is the switch clicked.  The chords are the shipped
defaults (`...CosmicSettings.Shortcuts/v1/defaults`: `Super+m` = `Maximize`, `Super+y` = `ToggleTiling`,
`Super+Up` = `Focus(Up)`), not a guess: Super+Up was the guess, and it moves focus, not the window.  Clicked with nothing
overlapping, the switch writes its value and the strip does not move: measured on 24.04 that is a 0 px
change, and 0 px is correct behaviour, not a result about the dock.

**What is compared.**  A dock is icons, which tesseract does not read and this harness does not recognise
with a model, so unlike the panel - which reads `Workspaces Applications ...` while drawn - the dock's state
is a difference between two screenshots taken about `VALIDATE_AFTER_S` after each click.  Measured on
2026-12-22 with the switch clicked and a window present, that difference was **58372 px on 10.17.91.235
(26.04)** and **0 px on 10.17.90.120 (24.04)** - which is the sort of release difference these items exist to
find, and the reason the precondition is established and measured rather than assumed.

Everything is restored in `finally`, including the tiling by state: Super+Y has no config key, so pressing it
blind can leave tiling on for the next test instead of off.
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
OFF = "Never"
ON = "OnOverlap"
STRIP_HEIGHT = 90
VALIDATE_AFTER_S = 1.5
#: still frames of the same strip measured 0 px, and the measured real change was tens of thousands of px, so
#: this line is nowhere near a decision.
STRIP_DIFFERS_PX = 1000


def _value() -> str | None:
    return read_config_value(CONFIG_ROOT, AUTOHIDE)


def _set_value(settings, want: str, *, item_id: str) -> bool:
    for attempt in range(3):
        if _value() == want:
            return True
        click = settings.act(LABEL, item_id=f"{item_id}.set-{want}-{attempt}",
                             config_roots=(CONFIG_ROOT, STATE_ROOT))
        print(f"[cosmic] {LABEL!r} click {attempt + 1}: {click.success} -> {_value()!r}", flush=True)
    return _value() == want


def _record(artifacts, report: dict, *, geometry: dict | None = None) -> None:
    """Put the flip's own measurements in the bundle: the strip's box and output, the pixel counts across each
    click, and the panel pid.  A green with no numbers is not evidence."""
    payload = dict(report)
    if geometry:
        payload["window_geometry"] = geometry
    artifacts.save_detection(ITEM, "verify", payload, step="flip")


def _pixels(first, second):
    """Pixel difference between two strip crops, or None when either crop failed.

    `if first and second` would raise on a numpy frame - "the truth value of an array with more than one
    element is ambiguous" - which is how this looked in a run on both boxes.
    """
    return changed(first, second)[0] if first is not None and second is not None else None


def _strip(settings, *, item_id: str, output: str | None = None, evidence: bool = False):
    """The dock's strip, and the words in the same strip, both from one output.

    Two things this fixes, both measured on 10.17.90.120 (24.04):

    * the text used to come from `panel_band`'s default **top** edge, so the pixels were the dock's and the
      words were the panel's - one measurement taken from two different strips, which is why the log printed
      panel words (`Dec 22, 3:32PM`) as if they were the dock's.  `edge="bottom"` reads the dock;
    * the crop has to be on the output the window is on.  The window was tiled at `[1925, 38, 1911, 1090]`
      (eDP-1) while the strip was cropped at `[0, 990, 1920, 90]` (HDMI-A-1), so the switch's effect was
      measured on a dock nothing overlapped, and 0 px was a correct reading of the wrong surface.
    """
    strip, box = settings.dock_snapshot(item_id=item_id, height=STRIP_HEIGHT, output=output,
                                        evidence=evidence)
    band = settings.panel_band(item_id=item_id, height=STRIP_HEIGHT, output=output, edge="bottom")
    return strip, box, band.get("text") or ""


@pytest.fixture
def dock_page(settings, autohide_off):
    """Desktop -> Dock, with both auto-hide switches off before anything in this file runs."""
    page = settings.go_to_page("desktop", item_id=ITEM)
    if not page.success:
        pytest.skip(f"Desktop page unreachable: {page.summary}")
    sub = settings.open_subpage("Dock", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"Dock sub-page did not open on this release: {sub.summary}")
    return sub


def _restore(settings, *, maximized: bool, tiled: bool) -> None:
    if maximized:
        settings.unmaximize_window(item_id=f"{ITEM}.cleanup")
    if tiled:
        settings.set_tiling(False, item_id=f"{ITEM}.cleanup")
    if _value() != OFF:
        _set_value(settings, OFF, item_id=f"{ITEM}.restore")
    if _value() != OFF:
        print(f"[cosmic] WARNING: {AUTOHIDE} left as {_value()!r}, expected {OFF!r}", flush=True)


def test_the_switch_writes_a_value_and_the_shell_does_not_restart(settings, dock_page):
    """The switch's own half: it stores a value, and applying it does not restart the panel process."""
    assert _value() == OFF, f"this test starts from auto-hide off, but {AUTOHIDE} reads {_value()!r}"
    try:
        pid_before = run_witness(DOCK_PID)["answer"]
        assert _set_value(settings, ON, item_id=ITEM), (
            f"clicking {LABEL!r} did not put {AUTOHIDE} at {ON!r}; it reads {_value()!r}")
        assert run_witness(DOCK_PID)["answer"] == pid_before and pid_before, (
            f"cosmic-panel restarted when the switch was toggled: {pid_before!r} -> "
            f"{run_witness(DOCK_PID)['answer']!r}")
    finally:
        _restore(settings, maximized=False, tiled=False)


def _flip_pair(settings, *, item_id: str, output: str | None = None) -> dict:
    """Auto-hide off, window state already established: click on, screenshot; click off, screenshot."""
    before_strip, box, before_text = _strip(settings, item_id=item_id, output=output,
                                        evidence=True)
    pid_before = run_witness(DOCK_PID)["answer"]

    assert _set_value(settings, ON, item_id=item_id), f"{LABEL!r} could not put {AUTOHIDE} at {ON!r}"
    time.sleep(VALIDATE_AFTER_S)
    on_strip, _, on_text = _strip(settings, item_id=item_id, output=output, evidence=True)

    assert _set_value(settings, OFF, item_id=item_id), f"{LABEL!r} could not return {AUTOHIDE} to {OFF!r}"
    time.sleep(VALIDATE_AFTER_S)
    off_strip, _, off_text = _strip(settings, item_id=item_id, output=output,
                                     evidence=True)

    return {"box": box, "before_text": before_text, "on_text": on_text, "off_text": off_text,
            "pixels_on": _pixels(before_strip, on_strip),
            "pixels_off": _pixels(on_strip, off_strip),
            "pids": [pid_before, run_witness(DOCK_PID)["answer"]]}


def test_the_dock_hides_immediately_with_tiling_enabled(settings, dock_page, artifacts):
    """"Enable tiling. 'Automatically hide dock' takes effect immediately." """
    tiled = False
    maximized = False
    try:
        surface = settings.window_output(item_id=ITEM)
        tiling = settings.set_tiling(True, item_id=ITEM)
        tiled = tiling.success
        if not tiled:
            pytest.skip(f"cannot establish the checkbox's precondition (tiling, Super+Y): "
                        f"{tiling.summary}")
        report = _flip_pair(settings, item_id=ITEM, output=surface)
        _record(artifacts, report)
        assert report["pixels_on"] is not None and report["pixels_on"] >= STRIP_DIFFERS_PX, (
            f"the dock strip at {report['box']} on {surface} did not change within {VALIDATE_AFTER_S} s of {LABEL!r} "
            f"going {OFF!r} -> {ON!r} with the window tiled: {report['pixels_on']} px; it read "
            f"{report['before_text']!r} before the click and {report['on_text']!r} after. The precondition "
            f"the checkbox names was established: {tiling.summary}")
        assert report["pixels_off"] is not None and report["pixels_off"] >= STRIP_DIFFERS_PX, (
            f"and it did not change again within {VALIDATE_AFTER_S} s of the switch returning to {OFF!r}: "
            f"{report['pixels_off']} px, reading {report['off_text']!r}")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, maximized=maximized, tiled=tiled)


def test_the_dock_hides_immediately_after_maximizing_with_tiling_disabled(settings, dock_page,
                                                        artifacts):
    """"Disable tiling; maximize a window. 'Automatically hide dock' takes effect immediately."

    Tiling off, then **Super+M** (`Maximize`).  The precondition is the press's own effect on the dock's
    strip; the window's box is recorded with it - `[2365, 77, 1032, 864]` -> `[1920, 32, 1920, 1168]` on
    24.04, `[2898, 129, 1032, 940]` -> `[2560, 32, 1707, 1035]` on 26.04 - and those boxes reach the bottom
    edge of the output, which is where the dock is.  The claim is the separate measurement of what the switch
    does to that strip.
    """
    tiled = False
    maximized = False
    try:
        surface = settings.window_output(item_id=ITEM)
        untiled = settings.set_tiling(False, item_id=ITEM)
        before_press, box, before_text = _strip(settings, item_id=ITEM, output=surface)
        maxed = settings.maximize_window(item_id=ITEM)
        maximized = True
        pressed_geometry = maxed.data.get("geometry_after", {})
        time.sleep(VALIDATE_AFTER_S)
        after_press, _, after_text = _strip(settings, item_id=ITEM, output=surface)
        press_pixels = _pixels(before_press, after_press)
        if press_pixels is None or press_pixels < STRIP_DIFFERS_PX:
            pytest.skip(
                f"cannot establish the checkbox's precondition (maximize a window, Super+M): with "
                f"{AUTOHIDE} = {_value()!r}, pressing Super+M changed the dock strip at {box} on "
                f"{surface} by {press_pixels} px ({before_text!r} -> {after_text!r}) and the window ended at "
                f"{pressed_geometry.get('window')} measured by {pressed_geometry.get('method')}, so no window "
                f"reached the dock's rows; maximize: {maxed.summary}; untile: {untiled.summary}")

        report = _flip_pair(settings, item_id=ITEM, output=surface)
        _record(artifacts, report, geometry=pressed_geometry)
        assert report["pixels_on"] is not None and report["pixels_on"] >= STRIP_DIFFERS_PX, (
            f"the dock strip at {box} on {surface} did not change within {VALIDATE_AFTER_S} s of {LABEL!r} going "
            f"{OFF!r} -> {ON!r} with a maximized window present - that same press moved this strip "
            f"{press_pixels} px, so the window was there: {report['pixels_on']} px")
        assert report["pixels_off"] is not None and report["pixels_off"] >= STRIP_DIFFERS_PX, (
            f"and it did not change again within {VALIDATE_AFTER_S} s of the switch returning to {OFF!r}: "
            f"{report['pixels_off']} px, reading {report['off_text']!r}")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, maximized=maximized, tiled=tiled)
