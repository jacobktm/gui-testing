"""Desktop -> Panel: "Enable tiling. 'Automatically hide panel' takes effect immediately." and
"Disable tiling; maximize a window. ... takes effect immediately."

Split into three tests so a red names the right half: the switch's own config write, then the immediacy of
its effect in each of the two window states the checkboxes name.

**Where the preconditions live, and how the first version of this file got them wrong.**  There is no tiling
switch on any Settings page - Desktop -> Window management reads `Super key action / Floating windows /
Window controls / Show active window hint / Focus navigation follows cursor / ...` - so the first version
reported the precondition as unestablishable.  It was looking at the wrong surface: tiling is the
compositor shortcut **Super+Y**, confirmed by the panel's own Tiling applet (`Tile current workspace`, `New
workspace behavior: Tiled | Floating`, `Toggle floating window  Super+G`), and maximizing a window is
**Super+Up**.

**Why the order of the two actions is the whole test.**  Measured on 10.17.90.120 (24.04) and
10.17.91.235 (26.04) on 2026-12-22, with `com.system76.CosmicPanel.Panel/v1/autohide` toggling between
`OnOverlap` (hide when something overlaps) and `Never` (always show):

    autohide `Never`,     tiled window  [1925, 38, 1911, 1090]   the panel kept its exclusive zone, so the
    tile afterwards                                            window sits below the panel and flipping the
                                                               switch afterwards moves the strip by 0 px
    autohide `OnOverlap`, tiled window  [1925, 6, 1912, 1122]    the window takes the panel's own rows

So the checkbox's order is the test's order: **set the switch, then create the overlap.**  And the witness
is a screenshot about a second or two after the toggle - the panel's strip read `Workspaces Applications
Dec 22, 12:15PM` whenever the panel was drawn on both boxes, so a strip that no longer reads as the panel,
or that differs from itself by thousands of pixels, is the panel hiding in the same session: same
`cosmic-panel` pid throughout, no logout.

Everything is restored in `finally`, including the switch's value: both boxes were found at `OnOverlap`, and
a probe that crashed partway earlier today left one at `Never`, which is enough to change the next run's
window geometry.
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
#: the two values the switch toggles between, both measured
HIDES = "OnOverlap"
ALWAYS = "Never"
#: what the strip reads while the panel is drawn, measured on both boxes
PANEL_WORDS = ("workspaces", "applications")
#: how long after the toggle to take the validating screenshot.  The checklist says "immediately", and the
#: measured repaint lands inside this window.
VALIDATE_AFTER_S = 1.5
#: the strip has to differ by more than this to count as having changed.  Two still frames of it measured
#: 0 px, and one clock digit is a few hundred, so hundreds is the line between "the panel moved" and
#: "something redrew".
STRIP_CHANGED_PX = 400
STRIP_HEIGHT = 44


@pytest.fixture
def panel_page(settings):
    """Open Desktop -> Panel, the page that carries the switch these checkboxes name."""
    nav = settings.go_to_page("desktop", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"Desktop page unreachable: {nav.summary}")
    sub = settings.open_subpage("Panel", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"Panel sub-page did not open: {sub.summary}")
    return sub


def _value() -> str | None:
    return read_config_value(CONFIG_ROOT, AUTOHIDE)


def _set_value(settings, want: str) -> bool:
    """Click the switch until the stored value says what is wanted.  Bounded, and it reports."""
    for _ in range(3):
        if _value() == want:
            return True
        settings.act(LABEL, item_id=f"{ITEM}.set-{want}", config_roots=(CONFIG_ROOT, STATE_ROOT))
    return _value() == want


def _strip(settings, *, item_id: str):
    """The panel's own strip, and what it reads: the panel says `Workspaces Applications ...` when drawn."""
    strip, box = settings.panel_snapshot(item_id=item_id, height=STRIP_HEIGHT)
    band = settings.panel_band(item_id=item_id, height=STRIP_HEIGHT)
    text = band.get("text") or ""
    return strip, box, text, any(word in text.lower() for word in PANEL_WORDS)


def _restore(settings, original_value: str | None, tiled: bool, maximized: bool) -> None:
    """Put the switch, the tiling and the window back.  Never asserts: this runs in cleanup.

    Tiling is restored by state, not by pressing the shortcut: it is a session-wide toggle with no config
    key, so pressing it blindly can turn it on for the next test instead of off.
    """
    if maximized:
        settings.unmaximize_window(item_id=f"{ITEM}.cleanup")
    if tiled:
        settings.set_tiling(False, item_id=f"{ITEM}.cleanup")
    if _value() != original_value:
        _set_value(settings, original_value if original_value else HIDES)
    if _value() != original_value:
        print(f"[cosmic] WARNING: {AUTOHIDE} left as {_value()!r}, expected {original_value!r}", flush=True)


def test_the_switch_writes_a_value_and_the_shell_does_not_restart(settings, panel_page):
    """The switch's own half: it stores one of the two measured values, and the panel process survives it."""
    original = _value()
    try:
        strip_before, box, text_before, drawn_before = _strip(settings, item_id=ITEM)
        result = settings.act(LABEL, item_id=ITEM, config_roots=(CONFIG_ROOT, STATE_ROOT))
        assert result.success, result.summary
        time.sleep(VALIDATE_AFTER_S)
        after = _value()
        assert after in (HIDES, ALWAYS), (
            f"clicking {LABEL!r} wrote {after!r}, which is neither of the measured values "
            f"({HIDES!r}, {ALWAYS!r})")
        assert after != original, f"{AUTOHIDE} did not change: {original!r} -> {after!r}"
        pid = run_witness(PANEL_PID)["answer"]
        assert pid and pid == run_witness(PANEL_PID)["answer"], (
            f"cosmic-panel is not one stable process across the toggle: {pid!r}")
        # Validated by screenshot, and only when the panel was drawn before the click: with no window over
        # the panel, `Never` -> `OnOverlap` has nothing to hide, and 0 px is the correct answer.
        strip_after, _, text_after, drawn_after = _strip(settings, item_id=ITEM)
        result.data["strip_box"] = box
        result.data["strip_pixels"] = changed(strip_before, strip_after)[0]
        result.data["reads_before"] = text_before
        result.data["reads_after"] = text_after
        if drawn_before and drawn_after and result.data["strip_pixels"] < STRIP_CHANGED_PX:
            print(f"[cosmic] NOTE: {LABEL!r} wrote {after!r} and the strip did not move "
                  f"({result.data['strip_pixels']} px): no window overlaps the panel, so there is nothing "
                  "for auto-hide to do.  The overlap cases are the next two tests.", flush=True)
    finally:
        _restore(settings, original, tiled=False, maximized=False)


def _overlap_pair(settings, *, item_id: str) -> dict:
    """Flip the switch with the overlap already in place, and read the strip a moment later each time.

    The window state is not touched here: it was established by the caller, and re-establishing it would
    measure the shortcut again instead of the switch.
    """
    assert _set_value(settings, ALWAYS), f"{LABEL!r} could not put {AUTOHIDE} at {ALWAYS!r}"
    time.sleep(VALIDATE_AFTER_S)
    shown_strip, box, shown_text, shown_words = _strip(settings, item_id=ITEM)
    pid_before = run_witness(PANEL_PID)["answer"]

    assert _set_value(settings, HIDES), f"{LABEL!r} could not put {AUTOHIDE} at {HIDES!r}"
    time.sleep(VALIDATE_AFTER_S)
    hidden_strip, _, hidden_text, hidden_words = _strip(settings, item_id=ITEM)

    assert _set_value(settings, ALWAYS), f"{LABEL!r} could not return {AUTOHIDE} to {ALWAYS!r}"
    time.sleep(VALIDATE_AFTER_S)
    back_strip, _, back_text, back_words = _strip(settings, item_id=ITEM)

    return {"box": box, "shown_text": shown_text, "shown_words": shown_words,
            "hidden_text": hidden_text, "hidden_words": hidden_words,
            "back_text": back_text, "back_words": back_words,
            "pixels": changed(shown_strip, hidden_strip)[0] if shown_strip is not None and hidden_strip is not None else None,
            # the return leg compares the HIDDEN strip with the restored one: comparing shown with back
            # measures a state that was deliberately put back, which is expected to be 0 px.
            "pixels_back": changed(hidden_strip, back_strip)[0] if hidden_strip is not None and back_strip is not None else None,
            "pids": [pid_before, run_witness(PANEL_PID)["answer"]]}


def test_the_panel_hides_immediately_behind_a_tiled_window(settings, panel_page):
    """"Enable tiling. 'Automatically hide panel' takes effect immediately."

    Preconditions are established in the checkbox's own order, and if the switch cannot be set or tiling does
    nothing, the test says so with its measurements instead of blaming the product.
    """
    original = _value()
    tiled = False
    try:
        tiling = settings.set_tiling(True, item_id=ITEM)
        tiled = tiling.success
        if not tiled:
            pytest.skip(f"cannot establish the checkbox's precondition (tiling, Super+Y): "
                        f"{tiling.summary}")
        geometry = settings.window_geometry(item_id=ITEM, phase="verify")
        if not geometry.get("window"):
            pytest.skip(f"the tiled window could not be measured, so its overlap with the panel is not "
                        f"established: {geometry.get('note')}; {tiling.summary}")
        if not geometry.get("covers_top"):
            pytest.skip(f"the tiled window does not reach the panel's rows, so auto-hide has nothing to "
                        f"hide: window {geometry.get('window')} measured by {geometry.get('method')} on "
                        f"{geometry.get('on_output')} of frame {geometry.get('frame')}")
        report = _overlap_pair(settings, item_id=ITEM)
        assert report["pixels"] >= STRIP_CHANGED_PX, (
            f"the panel strip at {report['box']} did not change when {LABEL!r} went "
            f"{ALWAYS!r} -> {HIDES!r} with a tiled window present: {report['pixels']} px; it read "
            f"{report['shown_text']!r} with the panel shown and {report['hidden_text']!r} with it set to "
            f"hide; window {geometry.get('window')} measured by {geometry.get('method')} on "
            f"{geometry.get('on_output')}; tiling: {tiling.summary}")
        assert report["pixels_back"] >= STRIP_CHANGED_PX, (
            f"and putting the switch back to {ALWAYS!r} did not move it either: {report['pixels_back']} px, "
            f"reading {report['back_text']!r}")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, original, tiled=tiled, maximized=False)


def test_the_panel_hides_immediately_behind_a_maximized_window(settings, panel_page):
    """"Disable tiling; maximize a window. 'Automatically hide panel' takes effect immediately."

    The other half of the same shortcut: tiling off, then Super+Up.  A maximized window has no visible border
    inside its own output, so the geometry verb reports no box for it; that is why this test's evidence is
    the strip's own content, and why a strip that changes while the switch flips is also proof the maximize
    happened.
    """
    original = _value()
    tiled = False
    maximized = False
    try:
        untiled = settings.set_tiling(False, item_id=ITEM)
        tiled = untiled.success
        maxed = settings.maximize_window(item_id=ITEM)
        maximized = maxed.success
        if not maximized:
            pytest.skip(f"cannot establish the checkbox's precondition (maximize a window, Super+Up): "
                        f"{maxed.summary}; tiling toggle: {untiled.summary}")
        report = _overlap_pair(settings, item_id=ITEM)
        assert report["pixels"] >= STRIP_CHANGED_PX, (
            f"the panel strip at {report['box']} did not change when {LABEL!r} went "
            f"{ALWAYS!r} -> {HIDES!r} with a maximized window present: {report['pixels']} px; it read "
            f"{report['shown_text']!r} with the panel shown and {report['hidden_text']!r} with it set to "
            f"hide; tiling toggle {untiled.summary}; maximize: {maxed.summary}")
        assert report["pixels_back"] >= STRIP_CHANGED_PX, (
            f"and putting the switch back to {ALWAYS!r} did not move it either: {report['pixels_back']} px, "
            f"reading {report['back_text']!r}")
        assert report["pids"][0] and report["pids"][0] == report["pids"][-1], (
            f"cosmic-panel restarted while the switch was toggled: {report['pids']}")
    finally:
        _restore(settings, original, tiled=tiled, maximized=maximized)
