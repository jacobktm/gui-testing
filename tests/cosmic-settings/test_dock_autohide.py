"""Desktop -> Dock: "Enable tiling. 'Automatically hide dock' takes effect immediately." and
"Disable tiling; maximize a window. ... takes effect immediately."

The same two checkboxes as the panel items, on the bottom edge.  Measured on 10.17.90.120 (24.04), the page
reads `Automatically dock hide  Position  Bottom on screen`, the key is
`com.system76.CosmicPanel.Dock/v1/autohide`, and it takes the same two values the panel's key does - with the
same default, off (`Never`), which the `autohide_off` fixture puts both switches into before these tests run
and restores afterwards.

**Why the window state has to exist before the click.**  The dock cannot be verified at all unless something
is in its rows, so the window state comes first - tiling on with **Super+Y**, or a maximized window with
**Super+Up** after tiling is turned off - and only then is the switch clicked.  Clicked with nothing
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


def _pixels(first, second):
    """Pixel difference between two strip crops, or None when either crop failed.

    `if first and second` would raise on a numpy frame - "the truth value of an array with more than one
    element is ambiguous" - which is how this looked in a run on both boxes.
    """
    return changed(first, second)[0] if first is not None and second is not None else None


def _strip(settings, *, item_id: str):
    """The dock's strip, and the words near it for context (icons will not OCR)."""
    strip, box = settings.dock_snapshot(item_id=item_id, height=STRIP_HEIGHT)
    band = settings.panel_band(item_id=item_id, height=STRIP_HEIGHT)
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


def _flip_pair(settings, *, item_id: str) -> dict:
    """Auto-hide off, window state already established: click on, screenshot; click off, screenshot."""
    before_strip, box, before_text = _strip(settings, item_id=item_id)
    pid_before = run_witness(DOCK_PID)["answer"]

    assert _set_value(settings, ON, item_id=item_id), f"{LABEL!r} could not put {AUTOHIDE} at {ON!r}"
    time.sleep(VALIDATE_AFTER_S)
    on_strip, _, on_text = _strip(settings, item_id=item_id)

    assert _set_value(settings, OFF, item_id=item_id), f"{LABEL!r} could not return {AUTOHIDE} to {OFF!r}"
    time.sleep(VALIDATE_AFTER_S)
    off_strip, _, off_text = _strip(settings, item_id=item_id)

    return {"box": box, "before_text": before_text, "on_text": on_text, "off_text": off_text,
            "pixels_on": _pixels(before_strip, on_strip),
            "pixels_off": _pixels(on_strip, off_strip),
            "pids": [pid_before, run_witness(DOCK_PID)["answer"]]}


def test_the_dock_hides_immediately_with_tiling_enabled(settings, dock_page):
    """"Enable tiling. 'Automatically hide dock' takes effect immediately." """
    tiled = False
    maximized = False
    try:
        tiling = settings.set_tiling(True, item_id=ITEM)
        tiled = tiling.success
        if not tiled:
            pytest.skip(f"cannot establish the checkbox's precondition (tiling, Super+Y): "
                        f"{tiling.summary}")
        report = _flip_pair(settings, item_id=ITEM)
        assert report["pixels_on"] is not None and report["pixels_on"] >= STRIP_DIFFERS_PX, (
            f"the dock strip at {report['box']} did not change within {VALIDATE_AFTER_S} s of {LABEL!r} "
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


def test_the_dock_hides_immediately_after_maximizing_with_tiling_disabled(settings, dock_page):
    """"Disable tiling; maximize a window. 'Automatically hide dock' takes effect immediately."

    Tiling off, then Super+Up.  A maximized window has no border inside its own output, so the precondition is
    read from the dock's strip: the press has to change it, which is the window reaching the dock's rows.  The
    claim is the separate measurement of what the switch does to that strip.
    """
    tiled = False
    maximized = False
    try:
        untiled = settings.set_tiling(False, item_id=ITEM)
        before_press, box, before_text = _strip(settings, item_id=ITEM)
        maxed = settings.maximize_window(item_id=ITEM)
        maximized = True
        time.sleep(VALIDATE_AFTER_S)
        after_press, _, after_text = _strip(settings, item_id=ITEM)
        press_pixels = _pixels(before_press, after_press)
        if press_pixels is None or press_pixels < STRIP_DIFFERS_PX:
            pytest.skip(
                f"cannot establish the checkbox's precondition (maximize a window, Super+Up): with "
                f"{AUTOHIDE} = {_value()!r}, pressing Super+Up changed the dock strip at {box} by "
                f"{press_pixels} px ({before_text!r} -> {after_text!r}), so no window reached the dock's "
                f"rows; maximize: {maxed.summary}; untile: {untiled.summary}")

        report = _flip_pair(settings, item_id=ITEM)
        assert report["pixels_on"] is not None and report["pixels_on"] >= STRIP_DIFFERS_PX, (
            f"the dock strip at {box} did not change within {VALIDATE_AFTER_S} s of {LABEL!r} going "
            f"{OFF!r} -> {ON!r} with a maximized window present - that same press moved this strip "
            f"{press_pixels} px, so the window was there: {report['pixels_on']} px")
        assert report["pixels_off"] is not None and report["pixels_off"] >= STRIP_DIFFERS_PX, (
            f"and it did not change again within {VALIDATE_AFTER_S} s of the switch returning to {OFF!r}: "
            f"{report['pixels_off']} px, reading {report['off_text']!r}")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, maximized=maximized, tiled=tiled)
