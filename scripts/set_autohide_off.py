#!/usr/bin/env python3
"""Put the panel and dock auto-hide switches into the state every panel/dock test starts from.

**Both switches have to be off before a panel or dock item runs**, and the reason is not tidiness: the
setting decides where the compositor places a tiled or maximized window.  Measured on 10.17.90.120
(24.04), with auto-hide on (`OnOverlap`) Super+Y tiles the window *into* the panel's rows
(`[1925, 6, 1912, 1122]`); with auto-hide off (`Never`) the same shortcut leaves it *below* them
(`[1925, 38, 1911, 1090]`).  A test that wants to watch the panel hide on a toggle has to start from one
of those two states knowingly, not inherit whichever the last run left behind.

`Never` - the panel and dock always drawn - is the default the switches start from.  An earlier version of
this file and of the tests restored `OnOverlap` instead, which was wrong in both directions: it is not the
default, and it left both boxes with auto-hide on, which then changed the next run's window geometry.

Each step prints what it did, in order, and the stored values are read back after each click rather than
assumed.  Nothing here is a verdict: this is setup, so it prints and does not assert.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.cosmic.state import CONFIG_ROOT, read_config_value  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "setup.autohide_off"
WANT = "Never"
TARGETS = [
    ("Panel", "Automatically hide panel", "com.system76.CosmicPanel.Panel/v1/autohide"),
    ("Dock", "Automatically dock hide", "com.system76.CosmicPanel.Dock/v1/autohide"),
]
wf = CosmicSettingsWorkflow(artifacts=None)


def current(key: str) -> str | None:
    return read_config_value(CONFIG_ROOT, key)


print("OPEN", wf.open_settings(item_id=ITEM).success, flush=True)
for subpage, label, key in TARGETS:
    print(f"--- {subpage}: {key} = {current(key)!r} (want {WANT!r})", flush=True)
    # The Desktop page's rows are a card list, and Settings reopens on whatever page the last run left it
    # on.  Asking for the `Panel` or `Dock` row without first being on Desktop is how this script's first
    # run reported "row 'Panel' not readable" on one box and "row 'Dock' not readable" on the other.
    page = wf.go_to_page("desktop", item_id=f"{ITEM}.{subpage.lower()}")
    print(f"    page Desktop: {page.success} | {page.summary}", flush=True)
    nav = wf.open_subpage(subpage, item_id=f"{ITEM}.{subpage.lower()}")
    print(f"    page {subpage}: {nav.success} | {nav.summary}", flush=True)
    for attempt in range(4):
        now = current(key)
        if now == WANT:
            break
        click = wf.act(label, item_id=f"{ITEM}.{subpage.lower()}-{attempt}")
        print(f"    click {attempt + 1}: {click.success} | {click.summary} -> {current(key)!r}", flush=True)
    print(f"    {key} now {current(key)!r}", flush=True)

print("CLOSE", wf.close_settings(item_id=ITEM).success, flush=True)
for _, _, key in TARGETS:
    print(f"FINAL {key} = {current(key)!r}", flush=True)
