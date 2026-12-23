"""Desktop -> Panel: "Enable tiling. 'Automatically hide panel' takes effect immediately." and
"Disable tiling; maximize a window. ... takes effect immediately."

Three tests, so a red says which half broke: the switch's own stored value, then the immediacy of its effect
in each of the two window states the checkboxes name.

**The order is the test.**  Auto-hide starts **off** (`Never`, the panel always drawn) and is put back that
way by the `autohide_off` fixture - the state this box is meant to be in, and the one `scripts/
set_autohide_off.py` resets it to.  Then, in the order the checkbox states it:

1. establish the window state - **Super+Y** for tiling (`ToggleTiling`), or **Super+M** for a maximized window
   (`Maximize`) after tiling is turned off.  Neither has a Settings switch: Desktop -> Window management reads
   `Super key action / Floating windows / Window controls / Show active window hint / ...` and has nothing to
   click, and the panel's own Tiling applet is what confirms the surface (`Tile current workspace`, `New
   workspace behavior: Tiled | Floating`, `Toggle floating window  Super+G`).  The chords are read from the
   compositor's shipped defaults, `/usr/share/cosmic/com.system76.CosmicSettings.Shortcuts/v1/defaults`, not
   from memory: that file says `Super+m` is `Maximize` and `Super+Up` is `Focus(Up)`, and an earlier version
   of this file pressed **Super+Up** for maximize - which is why the precondition never existed on either box,
   and why a "maximized window" produced a 0 px strip change that was measuring focus, not size;
2. screenshot the panel's strip, click the switch, and screenshot it again about `VALIDATE_AFTER_S` later -
   the strip read `Workspaces Applications Dec 22, ...` whenever the panel was drawn, so "the strip changed"
   is the panel appearing or hiding;
3. click back and screenshot again: it has to change a second time.

Why the window state has to exist before the click, measured on 10.17.90.120 (24.04): auto-hide also decides
where the compositor puts a tiled window, at `[1925, 38, 1911, 1090]` - below the panel - with the setting
off, and at `[1925, 6, 1912, 1122]` - in the panel's rows - with it on.  So clicking the switch is what moves
the panel in front of the window, and the before/after strip pair across that click is the whole claim.

The precondition has its own witness, so a missing precondition is never a product verdict:

* **tiling** from the window's box width - 1911 of 1920 px on 24.04 and 1706 of 1707 on 26.04, against 1032 px
  floating;
* **maximizing** from the strip the press itself moves, with the window's box recorded beside it.  A maximized
  window *is* measurable, measured on 2026-12-22: Super+M takes `[2365, 77, 1032, 864]` to
  `[1920, 32, 1920, 1168]` on 24.04 and `[2898, 129, 1032, 940]` to `[2560, 32, 1707, 1035]` on 26.04.  The
  box starts at y=32, which is inside the panel's rows (with auto-hide off a window stops at y~38), so the
  overlap is real but only a few pixels deep - which is why the strip, not a `covers_top` flag with 8 px of
  tolerance, is the witness that says whether the window is in front of the panel.  The earlier "a maximized
  window has no border to measure" was an artefact of Super+Up doing nothing at all.

Both halves also read their strip on the **output the window is on**: on 24.04 the first enabled output is
HDMI-A-1 while the window is tiled on eDP-1, and cropping the wrong screen's edge is how a correct switch
came to measure 0 px there.

Everything is restored in `finally`: the switch, the maximize, and the tiling - the last by state, because
Super+Y is a session-wide toggle with no config key and pressing it blindly can leave it on for the next
test.
"""
from __future__ import annotations

import time

import pytest

from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, read_config_value, run_witness
from harness.gui.framediff import changed

pytestmark = pytest.mark.cosmic_settings

ITEM = "desktop.panel_autohide_immediate"
LABEL = "Automatically hide panel"
AUTOHIDE = "com.system76.CosmicPanel.Panel/v1/autohide"
PANEL_PID = "pgrep -x cosmic-panel"
#: the two stored values, both measured.  `Never` is the default and the state every run starts from.
OFF = "Never"
ON = "OnOverlap"
#: what the strip reads while the panel is drawn, on both boxes
PANEL_WORDS = ("workspaces", "applications")
VALIDATE_AFTER_S = 1.5
STRIP_HEIGHT = 44
#: the strip has to differ by more than this to count as changed.  Two still frames of it measured 0 px, and
#: one clock digit is a few hundred, so this is the line between "the panel moved" and "something redrew".
STRIP_CHANGED_PX = 400


def _value() -> str | None:
    return read_config_value(CONFIG_ROOT, AUTOHIDE)


def _set_value(settings, want: str, *, item_id: str) -> bool:
    """Click the switch until the stored value says what is wanted.  Bounded, and it prints each click."""
    for attempt in range(3):
        if _value() == want:
            return True
        click = settings.act(LABEL, item_id=f"{item_id}.set-{want}-{attempt}",
                             config_roots=(CONFIG_ROOT, STATE_ROOT))
        print(f"[cosmic] {LABEL!r} click {attempt + 1}: {click.success} -> {_value()!r}", flush=True)
    return _value() == want


def _record(artifacts, report: dict, *, geometry: dict | None = None) -> None:
    """Put the flip's own measurements in the bundle.

    A green assertion with no numbers behind it is not evidence: the strip boxes, the pixel counts across each
    click, the outputs they were read on and the panel pid are what let a later reader tell "the panel moved
    52 000 px" from "an assertion happened to be true".
    """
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
    """The panel's own strip, and the words it reads - both from one output.

    `output` is the output the window is on (`window_output`).  Reading the first enabled output instead is
    what made the 24.04 dock item measure 0 px: the window was on eDP-1 and the strip was cropped from
    HDMI-A-1, a screen the window never overlapped, so a correct switch looked like a broken one.
    """
    strip, box = settings.panel_snapshot(item_id=item_id, height=STRIP_HEIGHT, output=output,
                                         evidence=evidence)
    band = settings.panel_band(item_id=item_id, height=STRIP_HEIGHT, output=output)
    text = band.get("text") or ""
    return strip, box, text, any(word in text.lower() for word in PANEL_WORDS)


@pytest.fixture
def panel_page(settings, autohide_off):
    """Desktop -> Panel, with both auto-hide switches off before anything in this file runs."""
    page = settings.go_to_page("desktop", item_id=ITEM)
    if not page.success:
        pytest.skip(f"Desktop page unreachable: {page.summary}")
    sub = settings.open_subpage("Panel", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"Panel sub-page did not open: {sub.summary}")
    return sub


def _restore(settings, *, maximized: bool, tiled: bool) -> None:
    """The switch, the window size and the tiling, back to where the box should be.  Never asserts."""
    if maximized:
        settings.unmaximize_window(item_id=f"{ITEM}.cleanup")
    if tiled:
        settings.set_tiling(False, item_id=f"{ITEM}.cleanup")
    if _value() != OFF:
        _set_value(settings, OFF, item_id=f"{ITEM}.restore")
    if _value() != OFF:
        print(f"[cosmic] WARNING: {AUTOHIDE} left as {_value()!r}, expected {OFF!r}", flush=True)


def test_the_switch_writes_a_value_and_the_shell_does_not_restart(settings, panel_page):
    """The switch's own half: it stores one of the two measured values, and the panel process survives it."""
    assert _value() == OFF, f"this test starts from auto-hide off, but {AUTOHIDE} reads {_value()!r}"
    try:
        pid_before = run_witness(PANEL_PID)["answer"]
        assert _set_value(settings, ON, item_id=ITEM), (
            f"clicking {LABEL!r} did not put {AUTOHIDE} at {ON!r}; it reads {_value()!r}")
        assert _value() == ON
        assert run_witness(PANEL_PID)["answer"] == pid_before and pid_before, (
            f"cosmic-panel restarted when the switch was toggled: {pid_before!r} -> "
            f"{run_witness(PANEL_PID)['answer']!r}")
    finally:
        _restore(settings, maximized=False, tiled=False)


def _flip_pair(settings, *, item_id: str, output: str | None = None) -> dict:
    """Auto-hide off, window state already established: click on, screenshot; click off, screenshot."""
    before_strip, box, before_text, before_words = _strip(settings, item_id=item_id,
                                                  output=output, evidence=True)
    pid_before = run_witness(PANEL_PID)["answer"]

    assert _set_value(settings, ON, item_id=item_id), (
        f"{LABEL!r} could not put {AUTOHIDE} at {ON!r}")
    time.sleep(VALIDATE_AFTER_S)
    on_strip, _, on_text, on_words = _strip(settings, item_id=item_id, output=output,
                                        evidence=True)

    assert _set_value(settings, OFF, item_id=item_id), (
        f"{LABEL!r} could not return {AUTOHIDE} to {OFF!r}")
    time.sleep(VALIDATE_AFTER_S)
    off_strip, _, off_text, off_words = _strip(settings, item_id=item_id, output=output,
                                         evidence=True)

    return {"box": box,
            "before_text": before_text, "before_words": before_words,
            "on_text": on_text, "on_words": on_words,
            "off_text": off_text, "off_words": off_words,
            # each click is compared with the screenshot taken just before it, which is the only pair that
            # can answer "did it take effect immediately"; comparing the two `off` readings would measure a
            # state that was deliberately restored
            "pixels_on": _pixels(before_strip, on_strip),
            "pixels_off": _pixels(on_strip, off_strip),
            "pids": [pid_before, run_witness(PANEL_PID)["answer"]]}


def test_the_panel_hides_immediately_with_tiling_enabled(settings, panel_page, artifacts):
    """"Enable tiling. 'Automatically hide panel' takes effect immediately." """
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
        assert report["pixels_on"] is not None and report["pixels_on"] >= STRIP_CHANGED_PX, (
            f"the panel strip at {report['box']} on {surface} did not change within {VALIDATE_AFTER_S} s of {LABEL!r} "
            f"going {OFF!r} -> {ON!r} with the window tiled: {report['pixels_on']} px; it read "
            f"{report['before_text']!r} before the click and {report['on_text']!r} after it. The "
            f"precondition the checkbox names was established: {tiling.summary}")
        assert report["pixels_off"] is not None and report["pixels_off"] >= STRIP_CHANGED_PX, (
            f"and it did not change again within {VALIDATE_AFTER_S} s of the switch returning to {OFF!r}: "
            f"{report['pixels_off']} px, reading {report['off_text']!r}")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, maximized=maximized, tiled=tiled)


def test_the_panel_hides_immediately_after_maximizing_with_tiling_disabled(settings, panel_page,
                                                          artifacts):
    """"Disable tiling; maximize a window. 'Automatically hide panel' takes effect immediately."

    Tiling off first, because that is the checkbox's order, then **Super+M** (`Maximize`, from the shipped
    defaults).  The precondition is the press's own effect on the panel's strip: if a window came into the
    panel's rows, that strip has to change.  The window's box is recorded alongside it - measured,
    `[2365, 77, 1032, 864]` -> `[1920, 32, 1920, 1168]` on 24.04 and `[2898, 129, 1032, 940]` ->
    `[2560, 32, 1707, 1035]` on 26.04 - and it is the box that shows the overlap is only a few pixels deep
    (the window starts at y=32, inside a panel that ends near y=38), which is why the strip carries the
    precondition and a `covers_top` flag with 8 px of tolerance would have denied it.

    The claim is then a separate measurement: what the switch does to that same strip.
    """
    tiled = False
    maximized = False
    try:
        surface = settings.window_output(item_id=ITEM)
        untiled = settings.set_tiling(False, item_id=ITEM)
        before_press, box, before_text, _ = _strip(settings, item_id=ITEM, output=surface)
        maxed = settings.maximize_window(item_id=ITEM)
        maximized = True
        pressed_geometry = maxed.data.get("geometry_after", {})
        time.sleep(VALIDATE_AFTER_S)
        after_press, _, after_text, _ = _strip(settings, item_id=ITEM, output=surface)
        press_pixels = _pixels(before_press, after_press)
        if press_pixels is None or press_pixels < STRIP_CHANGED_PX:
            pytest.skip(
                f"cannot establish the checkbox's precondition (maximize a window, Super+M): with "
                f"{AUTOHIDE} = {_value()!r}, pressing Super+M changed the panel strip at {box} on "
                f"{surface} by {press_pixels} px ({before_text!r} -> {after_text!r}) and the window ended at "
                f"{pressed_geometry.get('window')} measured by {pressed_geometry.get('method')}, so no window "
                f"reached the panel's rows; maximize: {maxed.summary}; untile: {untiled.summary}")

        report = _flip_pair(settings, item_id=ITEM, output=surface)
        _record(artifacts, report, geometry=pressed_geometry)
        assert report["pixels_on"] is not None and report["pixels_on"] >= STRIP_CHANGED_PX, (
            f"the panel strip at {box} on {surface} did not change within {VALIDATE_AFTER_S} s of {LABEL!r} going "
            f"{OFF!r} -> {ON!r} with a maximized window present - and the same press moved that strip "
            f"{press_pixels} px, so the window was there: {report['pixels_on']} px; it read "
            f"{report['before_text']!r} before the click and {report['on_text']!r} after")
        assert report["pixels_off"] is not None and report["pixels_off"] >= STRIP_CHANGED_PX, (
            f"and it did not change again within {VALIDATE_AFTER_S} s of the switch returning to {OFF!r}: "
            f"{report['pixels_off']} px, reading {report['off_text']!r}")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, maximized=maximized, tiled=tiled)
