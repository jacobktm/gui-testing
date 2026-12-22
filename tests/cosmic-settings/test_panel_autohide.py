"""Checklist item 11: with tiling enabled, "Automatically hide panel" takes effect immediately.

    Enable tiling.  "Automatically hide panel" takes effect immediately.

Label measured on 10.17.90.120 (24.04, 2026-12-22): the toggle is reached at Desktop -> **Panel**,
whose page reads `Panel Behavior and positions @ Automatically hide panel Position Top on screen Show
display All displays ... Style ... Size Small Large ...`.  The switch writes
`com.system76.CosmicPanel*/v1/...` - the key names are recorded per run rather than hard-coded,
because finding them is part of what this suite contributes.

The checkbox carries a **precondition**, and the first run of this test proved why it matters.  On an
empty desktop the switch wrote its config key and the panel strip changed **0 pixels** - not a product
fault, because auto-hide has nothing to hide behind.  The claim "takes effect immediately" is only
testable with something to cover the panel, so this file splits the item:

* the **setting applies** half: the config write, asserted, no precondition needed;
* the **immediate repaint** half: asserted only with the precondition established (tiling enabled, or
  a maximized window for item 12), and reported as a skip naming the measured 0 px when it cannot be.

Both halves restore what they changed, in `finally`, because a panel left hidden changes what every
later GUI item on this box sees.
"""
from __future__ import annotations

import pytest

from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, diff_config, run_witness, snapshot_config
from harness.gui.framediff import changed

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "panel.autohide_immediate_with_tiling_on"
PANEL_PID = "pgrep -x cosmic-panel"


@pytest.fixture
def panel_page(settings):
    """Desktop -> Panel, or a skip naming the hop that failed.

    A sub-page that does not open is a locator failure, not a product failure, and the two must not
    share a verdict: this fixture skips so the item reports as unrun rather than red.
    """
    nav = settings.go_to_page("desktop", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"Desktop page unreachable: {nav.summary}")
    sub = settings.open_subpage("Panel", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"Panel sub-page did not open: {sub.summary} "
                    f"new words={((sub.data or {}).get('new_words') or [])[:12]}")
    return sub


def _touched_keys(root, before):
    delta = diff_config(before, snapshot_config(root))
    return delta["appeared"] + delta["changed"] + delta["gone"]


def test_the_switch_writes_its_setting(settings, panel_page):
    """The state half: a working switch stores a key under a cosmic config root.

    Asserted on the *panel* namespace rather than a fixed key name: which file holds it is a fact
    about the release, and the suite's job is to record it.  A key outside the panel namespace is a
    finding, so unrelated writes still fail this test.
    """
    before = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    toggled = False
    try:
        result = settings.act("Automatically hide panel", item_id=ITEM,
                              config_roots=(CONFIG_ROOT, STATE_ROOT))
        toggled = result.success
        assert result.success, (
            f"the switch produced no config write and no witness movement: {result.summary}; "
            f"hover_only={result.data.get('hover_only')}, diff={result.data.get('config_diff')}")
        touched = [key for root in (CONFIG_ROOT, STATE_ROOT) for key in _touched_keys(root, before[root])]
        assert touched, f"no config key changed under either root: {result.data['config_diff']}"
        panel_keys = [key for key in touched if "panel" in key.lower()]
        assert panel_keys, (
            f"the panel switch wrote keys that do not mention the panel: {touched}")
        result.data["keys_written"] = panel_keys
    finally:
        if toggled:
            settings.act("Automatically hide panel", item_id=f"{ITEM}.undo",
                         config_roots=(CONFIG_ROOT, STATE_ROOT))


def test_the_panel_repaints_immediately_with_a_window_to_hide_behind(settings, panel_page):
    """The immediacy half, preconditioned exactly as the checkbox words it.

    Measured without the precondition: the strip changed 0 px while the config key was written.  With
    tiling enabled - the checkbox's own precondition - the strip must change within one capture, and
    `cosmic-panel` must keep the same pid, because a strip that only changes after the shell restarts
    is the failure this item exists to catch.
    """
    pid_before = run_witness(PANEL_PID)["answer"]
    if not pid_before:
        pytest.skip(f"no {PANEL_PID!r} process: there is no panel to auto-hide")

    precondition = settings.enable_tiling(item_id=ITEM)
    if not precondition.success:
        pytest.skip(
            "cannot establish the checkbox's precondition (Enable tiling): "
            f"{precondition.summary}; measured without it: strip changed 0 px while the config key "
            "was written")

    before_strip, box = settings.panel_snapshot(item_id=ITEM)
    assert before_strip is not None and box, "no panel strip to compare against"

    toggled = False
    try:
        result = settings.act("Automatically hide panel", item_id=ITEM,
                              config_roots=(CONFIG_ROOT, STATE_ROOT))
        toggled = result.success
        assert result.success, result.summary

        after_strip, _ = settings.panel_snapshot(item_id=ITEM)
        assert after_strip is not None, "no frame after the click"
        pixels, _boxes = changed(before_strip, after_strip)
        assert pixels > 500, (
            f"the panel strip did not repaint with tiling enabled ({pixels} px in {box}); "
            f"config diff {result.data['config_diff']}")

        pid_after = run_witness(PANEL_PID)["answer"]
        assert pid_after == pid_before, (
            f"cosmic-panel restarted ({pid_before} -> {pid_after}): the strip changed because the "
            "shell came back, not because the setting applied immediately")
        result.data["panel_strip_pixels"] = pixels
    finally:
        if toggled:
            settings.act("Automatically hide panel", item_id=f"{ITEM}.undo2",
                         config_roots=(CONFIG_ROOT, STATE_ROOT))
        settings.disable_tiling(item_id=ITEM)
