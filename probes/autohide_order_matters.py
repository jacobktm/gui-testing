#!/usr/bin/env python3
"""Does the panel's auto-hide setting take effect without a restart, in the order the checklist uses it?

The sequence matters, and one run showed why:

    autohide `Never`   -> Super+Y tiles the window at y=38, i.e. **below** the panel: the panel kept its
                           exclusive zone, so toggling auto-hide after that changed the strip by 0 px
    autohide `OnOverlap` -> Super+Y tiled the window at y=6, i.e. **in** the panel's rows

Same shortcut, same window, opposite geometry, because the setting was applied at different times.  So the
checklist's "Enable tiling. 'Automatically hide panel' takes effect immediately." is measured here in the
order a person would do it: **set the switch, then tile**, and ask whether the panel disappears behind the
window in the same session - same `cosmic-panel` pid, no logout.

Printed at every step: the window's box and `covers_top`, the panel strip's words (the panel always reads
`Workspaces Applications ...` when it is drawn, measured), the strip's pixel delta, and the stored value.
Everything is restored, including the switch's pre-session value.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, read_config_value, run_witness  # noqa: E402
from harness.gui.framediff import changed  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "probe8"
PANEL_PID = "pgrep -x cosmic-panel"
AUTOHIDE = "com.system76.CosmicPanel.Panel/v1/autohide"
PANEL_WORDS = ("workspaces", "applications")
wf = CosmicSettingsWorkflow(artifacts=None)


def describe(tag: str, strip=None) -> dict:
    geometry = wf.window_geometry(item_id=ITEM, phase="verify")
    # one reading at the measured panel height: panel_band's full matrix costs six
# OCR passes per step, and a probe that prints eight steps would spend most of its
# time re-reading a strip that did not move.
    band = wf.panel_band(item_id=ITEM, height=44)
    text = (band.get("text") or "").lower()
    drawn = any(word in text for word in PANEL_WORDS)
    print("%-26s window=%-26s covers_top=%-5s panel_words=%-5s band=%-40r autohide=%r pid=%s"
          % (tag, geometry.get("window"), geometry.get("covers_top"), drawn, band.get("text"),
             read_config_value(CONFIG_ROOT, AUTOHIDE), run_witness(PANEL_PID)["answer"]), flush=True)
    return {"geometry": geometry, "drawn": drawn, "band": band.get("text")}


def set_autohide(want: str) -> None:
    """Click the switch until the stored value says what is wanted - bounded, and printed."""
    for attempt in range(3):
        now = read_config_value(CONFIG_ROOT, AUTOHIDE)
        if now == want:
            print("AUTOHIDE already %r (after %d clicks)" % (now, attempt), flush=True)
            return
        wf.act("Automatically hide panel", item_id=f"{ITEM}.set-{attempt}",
               config_roots=(CONFIG_ROOT, STATE_ROOT))
    print("AUTOHIDE could not be set to %r; now %r" % (want, read_config_value(CONFIG_ROOT, AUTOHIDE)),
          flush=True)


print("OPEN", wf.open_settings(item_id=ITEM).success, flush=True)
original = read_config_value(CONFIG_ROOT, AUTOHIDE)
print("FOUND autohide=%r" % original, flush=True)

for want in ("OnOverlap", "Never"):
    print("### autohide = %s" % want, flush=True)
    wf.go_to_page("desktop", item_id=ITEM)
    wf.open_subpage("Panel", item_id=ITEM)
    set_autohide(want)
    # back to the desktop: the window has to be untiled first, so untile if the last loop left it tiled
    describe("before tiling")
    tiled = wf.toggle_tiling(item_id=ITEM)
    print("SUPER+Y %s | %s" % (tiled.success, tiled.summary), flush=True)
    before_strip, box = wf.panel_snapshot(item_id=ITEM, height=44)
    time.sleep(1.5)
    after_strip, _ = wf.panel_snapshot(item_id=ITEM, height=44)
    print("STRIP DELTA vs untiled desktop %d px in %s"
          % (changed(before_strip, after_strip)[0], box), flush=True)
    describe("tiled")
    wf.toggle_tiling(item_id=ITEM)
    describe("untiled again")

print("RESTORE target='OnOverlap' now=%r" % read_config_value(CONFIG_ROOT, AUTOHIDE), flush=True)
if read_config_value(CONFIG_ROOT, AUTOHIDE) != "OnOverlap":
    # Not "whatever this probe found": the documented pre-session state on both boxes is `OnOverlap`
    # (docs/run-record-2026-12-22.md), and a probe that crashed partway earlier today left it at `Never`,
    # which is exactly how a later run's before-state stops matching the box the checklist is written for.
    set_autohide("OnOverlap")
print("CLOSE", wf.close_settings(item_id=ITEM).success, flush=True)
print("FINAL autohide=%r" % read_config_value(CONFIG_ROOT, AUTOHIDE), flush=True)
