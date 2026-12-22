#!/usr/bin/env python3
"""Items 11-14: tiling (**Super+Y**), maximize (**Super+M**), and what each does to the panel's rows.

Three corrections from the user drove this file: tiling is toggled with **Super+Y**, not by any switch on a
Settings page; after *disabling* tiling the checklist **maximizes a window**; and the maximize chord is
**Super+M**, which the compositor's shipped defaults confirm (`/usr/share/cosmic/com.system76.CosmicSettings
.Shortcuts/v1/defaults`, line 89: `(modifiers: [Super], key: "m"): Maximize`).  My first probe searched
Desktop -> Window management for a tiling control; it found none, which was true and was the wrong surface.

What an earlier version of this probe measured on 10.17.90.120 (24.04), and why none of it settled the
items.  Its "maximize" row is **invalid**: it pressed Super+Up, which that same defaults file binds to
`Focus(Up)` (line 11), so it moved focus and never resized anything.

    floating window       [2365, 77, 1032, 852]
    Super+Y -> tiled     [1925, 6, 1912, 1122]     the window reaches the panel's rows
    Super+Y again            back to floating      a toggle, and it writes no config key
    Super+Up -> "maximize"      None               NOT a maximize: Focus(Up), the window kept its size
    "Automatically hide panel"  autohide `OnOverlap` -> `Never`, panel strip 0 px

The `None` in that fourth row was read as "the scan lost the window", and it was really "the window never
changed".  So this version measures the window as **the region that differs from the desktop captured before
Settings was opened**, one output at a time, and takes the readings in the order the checkboxes do, so the
difference between "the switch did nothing" and "nothing was overlapping" is visible:

    floating -> tile -> toggle switch -> tile back -> maximize (Super+M) -> toggle switch -> restore

Printed at every step: the window's box, the output that box lies on, the panel strip's text, and the stored
`autohide` value.  The output matters: on 24.04 the first enabled output is HDMI-A-1 while the window is on
eDP-1, and a strip cropped from the wrong screen measures 0 px no matter what the product does.  Everything
is restored, including both auto-hide keys, whose starting state is **off** (`Never`, the default).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import time  # noqa: E402

from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, read_config_value, run_witness  # noqa: E402
from harness.gui.framediff import changed  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "probe7"
PANEL_PID = "pgrep -x cosmic-panel"
PANEL_AUTOHIDE = "com.system76.CosmicPanel.Panel/v1/autohide"
DOCK_AUTOHIDE = "com.system76.CosmicPanel.Dock/v1/autohide"
#: the auto-hide values these boxes were found with, recorded in docs/run-record-2026-12-22.md.  A probe
#: that stops partway must not leave the next run's before-state changed.
TARGETS = {PANEL_AUTOHIDE: "OnOverlap", DOCK_AUTOHIDE: None}
wf = CosmicSettingsWorkflow(artifacts=None)


def describe(tag: str, strip=None) -> dict:
    """One line per step: the window's box, what the panel strip says, and what the config says."""
    geometry = wf.window_geometry(item_id=ITEM, phase="verify")
    # one reading at the measured panel height: panel_band's full matrix costs six
# OCR passes per step, and a probe that prints eight steps would spend most of its
# time re-reading a strip that did not move.
    band = wf.panel_band(item_id=ITEM, height=44)
    print("%-24s window=%-26s top=%-5s on=%-9s band=%-42r autohide=%r pid=%s"
          % (tag, geometry.get("window"), geometry.get("covers_top"), geometry.get("on_output"),
             band.get("text"), read_config_value(CONFIG_ROOT, PANEL_AUTOHIDE),
             run_witness(PANEL_PID)["answer"]), flush=True)
    return geometry


print("OPEN", wf.open_settings(item_id=ITEM).success, flush=True)
print("FOUND autohide=%r dock=%r" % (read_config_value(CONFIG_ROOT, PANEL_AUTOHIDE),
                                     read_config_value(CONFIG_ROOT, DOCK_AUTOHIDE)), flush=True)
describe("00 floating")

# --- item 11: enable tiling, then the panel's switch, in that order ------------------------------
press1 = wf.toggle_tiling(item_id=ITEM)
print("SUPER+Y #1 %s | %s" % (press1.success, press1.summary), flush=True)
tiled = describe("01 tiled")
strip_before, box = wf.panel_snapshot(item_id=ITEM, height=44)
toggle = wf.act("Automatically hide panel", item_id=ITEM, config_roots=(CONFIG_ROOT, STATE_ROOT))
print("PANEL SWITCH %s | %s" % (toggle.success, toggle.summary), flush=True)
time.sleep(1.2)
after_strip, _ = wf.panel_snapshot(item_id=ITEM, height=44)
print("STRIP DELTA %d px in %s" % (changed(strip_before, after_strip)[0], box), flush=True)
describe("02 tiled, switch flipped", strip=after_strip)
tiled_now = describe("03 tiled, geometry again")

# --- back to floating, then maximize: items 12 and 14 -------------------------------------------
press2 = wf.toggle_tiling(item_id=ITEM)
print("SUPER+Y #2 %s | %s" % (press2.success, press2.summary), flush=True)
describe("04 floating again")
maxed = wf.maximize_window(item_id=ITEM)
print("SUPER+UP %s | %s" % (maxed.success, maxed.summary), flush=True)
max_geometry = describe("05 maximized")
strip_before, box = wf.panel_snapshot(item_id=ITEM, height=44)
wf.act("Automatically hide panel", item_id=f"{ITEM}.max", config_roots=(CONFIG_ROOT, STATE_ROOT))
time.sleep(1.2)
after_strip, _ = wf.panel_snapshot(item_id=ITEM, height=44)
print("STRIP DELTA (maximized) %d px" % changed(strip_before, after_strip)[0], flush=True)
describe("06 maximized, switch flipped")

# --- the dock's switch, on the bottom edge --------------------------------------------------------
wf.go_to_page("desktop", item_id=ITEM)
dock = wf.open_subpage("Dock", item_id=ITEM)
print("DOCK PAGE %s | %s" % (dock.success, dock.summary), flush=True)
dock_strip, dock_box = wf.dock_snapshot(item_id=ITEM, height=90)
print("DOCK STRIP box=%s" % (dock_box,), flush=True)
dock_toggle = wf.act("Automatically dock hide", item_id=ITEM, config_roots=(CONFIG_ROOT, STATE_ROOT))
print("DOCK SWITCH %s | %s" % (dock_toggle.success, dock_toggle.summary), flush=True)
time.sleep(1.2)
after_dock, _ = wf.dock_snapshot(item_id=ITEM, height=90)
if dock_strip is not None and after_dock is not None:
    print("DOCK STRIP DELTA %d px, dock autohide now %r"
          % (changed(dock_strip, after_dock)[0], read_config_value(CONFIG_ROOT, DOCK_AUTOHIDE)),
          flush=True)
describe("07 dock switch flipped")

# --- restore -------------------------------------------------------------------------------------
wf.unmaximize_window(item_id=ITEM)
describe("08 unmaximized")
for key, target in TARGETS.items():
    label = "Automatically hide panel" if key == PANEL_AUTOHIDE else "Automatically dock hide"
    for attempt in range(3):
        now = read_config_value(CONFIG_ROOT, key)
        if now == target:
            break
        wf.act(label, item_id=f"{ITEM}.restore-{key.split('/')[-1]}-{attempt}",
               config_roots=(CONFIG_ROOT, STATE_ROOT))
    print("RESTORE %s target=%r now=%r" % (key, target, read_config_value(CONFIG_ROOT, key)), flush=True)
print("CLOSE", wf.close_settings(item_id=ITEM).success, flush=True)
print("FINAL autohide=%r dock=%r" % (read_config_value(CONFIG_ROOT, PANEL_AUTOHIDE),
                                     read_config_value(CONFIG_ROOT, DOCK_AUTOHIDE)), flush=True)
