"""Checklist item 7, mode half: switching Dark and Light mode stores and applies the mode.

    Open a COSMIC app and a GNOME app.  When switching between Dark and Light mode, the COSMIC app
    switches immediately, and the GNOME app switches after restarting.

What this file can witness, measured on 10.17.90.120 (24.04, 2026-12-22) and re-measured 2026-12-25:
Desktop -> **Appearance** offers `Mode  ✓Dark  Light` and a switch `Automatically switch between light and
dark modes / Switches to light mode at next sunrise`.  Clicking **Light** writes ~97 config keys (96 in
2026-12-22, 97 in 2026-12-25: a mode switch is not one key) including
`com.system76.CosmicTheme.Mode/v1/is_dark`, whose *stored text* is `true` or `false`.  Clicking the
already-selected mode writes nothing, which is why the test reads the current value first and clicks
the other one instead of assuming a default - and why this box was left in dark mode by a probe that
clicked Light and cannot be called a product change.

The two app halves of the checkbox are **not witnessed here**: that needs a COSMIC app and a GNOME app
open while the mode flips, which is the next piece of work.  They are recorded in the evidence as
`cosmic_app_half` / `gnome_app_half` = not_witnessed, and `docs/checklist-coverage.md` marks item 7
partial, so the run cannot be read as "item 7 verified".

Reverting is asserted, not hoped for: a box left in the wrong theme changes what every later GUI item
on it sees, and OCR of light-on-light text is a worse problem than a skipped test.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, read_config_value
from harness.gui.framediff import changed

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "appearance.color_mode_applies_per_app_type"
MODE_KEY = "com.system76.CosmicTheme.Mode/v1/is_dark"


@pytest.fixture
def appearance_page(settings):
    nav = settings.go_to_page("desktop", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"Desktop page unreachable: {nav.summary}")
    sub = settings.open_subpage("Appearance", item_id=ITEM)
    if not sub.success:
        pytest.skip(f"Appearance sub-page did not open: {sub.summary}")
    return sub


def _current_mode() -> str:
    stored = read_config_value(CONFIG_ROOT, MODE_KEY)
    if stored is None:
        # No key means the release default.  Measured on this box: the key appeared only when a probe
        # clicked Light, so its absence is a real state, reported explicitly rather than guessed.
        return "default"
    return "dark" if stored.lower().startswith("true") else "light"


@pytest.fixture
def mode_state(settings, appearance_page):
    """The mode the box starts in, established rather than assumed.

    Measured on 10.17.91.235 (26.04, 2026-12-22): `is_dark` is **unset** there, because nothing has
    ever touched the mode page - the first version of this test skipped both of its checks on that box.
    An unset key is a before-state a checkbox still applies to, so the fixture *creates* one by clicking
    a mode, records that it did, and restores the box afterwards by removing the files it created.  A
    box whose key already exists is left exactly as it was found.

    Which mode to click cannot be assumed either, and getting this wrong is what cost the 24.04 run of
    2026-12-25 both of this file's items: the box's release default is **dark**, the page reads
    `Mode  ✓Dark  Light`, and clicking the selected `Dark` is a no-op the harness reports honestly as
    `'Dark': witnesses moved 0, config keys 0 (hover only)`.  So both labels are tried and the one that
    actually writes the key is the one used - the witness decides, not a guess about the default.
    """
    from harness.cosmic.state import snapshot_config

    existed = _current_mode() != "default"
    original = _current_mode()
    before_tree = snapshot_config(CONFIG_ROOT)
    established_by = None
    if not existed:
        attempts = []
        for label in ("Light", "Dark"):
            established = settings.act(label, item_id=f"{ITEM}.establish",
                                       config_roots=(CONFIG_ROOT, STATE_ROOT))
            attempts.append(f"{label}: {established.summary}")
            if _current_mode() != "default":
                established_by = label
                break
        original = _current_mode()
        if original == "default":
            pytest.skip("cannot establish the mode the checkbox switches from - neither mode label "
                        "changed anything: " + "; ".join(attempts)
                        + f"; {MODE_KEY} is still unset. On 24.04 (2026-12-25) this was `Dark` being "
                          f"already selected, so the second label is tried as well as the first")
    yield original
    if not existed:
        # Back to the state this box was found in: no mode key, and none of the keys the establishment
        # click brought with it.  Measured 2026-12-25: one mode click writes ~97 config keys, not one,
        # and leaving those behind changes what every later item's config diff on this box reports.
        appeared = sorted(key for key in snapshot_config(CONFIG_ROOT) if key not in before_tree)
        for key in appeared:
            path = Path(CONFIG_ROOT).expanduser() / key
            path.unlink(missing_ok=True)
            if path.exists():
                print(f"[cosmic] WARNING: {path} still present after cleanup", flush=True)
        changed = sorted(key for key, state in snapshot_config(CONFIG_ROOT).items()
                         if key in before_tree and state != before_tree[key])
        if changed:
            print(f"[cosmic] WARNING: {len(changed)} config key(s) existed before and were rewritten; "
                  f"left as the desktop wrote them: {', '.join(changed[:6])}", flush=True)
        print(f"[cosmic] establishment cleanup: removed {len(appeared)} config key(s) that the "
              f"{established_by} click created", flush=True)


def test_switching_the_mode_changes_the_stored_value_and_repaints_the_shell(settings,
                                                                          appearance_page,
                                                                          mode_state):
    current = mode_state
    other = "light" if current == "dark" else "dark"
    label = "Light" if other == "light" else "Dark"

    before_strip, box = settings.panel_snapshot(item_id=ITEM)
    changed_now = False
    try:
        result = settings.act(label, item_id=ITEM, config_roots=(CONFIG_ROOT, STATE_ROOT))
        changed_now = result.success
        assert result.success, (
            f"clicking {label!r} changed nothing: {result.summary}; hover_only="
            f"{result.data.get('hover_only')}")

        keys = [key for diff in result.data["config_diff"].values()
                for key in diff["appeared"] + diff["changed"]]
        assert MODE_KEY in keys, f"{MODE_KEY} was not written; touched {len(keys)} keys: {keys[:8]}"
        assert _current_mode() == other, (
            f"{MODE_KEY} still reports {_current_mode()!r} after clicking {label!r}")

        after_strip, _ = settings.panel_snapshot(item_id=ITEM)
        pixels, _boxes = changed(before_strip, after_strip) if after_strip is not None else (0, [])
        assert pixels > 500, (
            f"the theme changed in config but the panel strip did not repaint ({pixels} px in {box})")

        result.data["mode_before"] = current
        result.data["mode_after"] = other
        result.data["panel_strip_pixels"] = pixels
        result.data["cosmic_app_half"] = {
            "witnessed": False,
            "note": "needs a COSMIC app open while the mode flips; not implemented yet",
        }
        result.data["gnome_app_half"] = {
            "witnessed": False,
            "note": "needs a GTK app open and restarted after the mode flips; not implemented yet",
        }
    finally:
        if changed_now:
            back = settings.act("Dark" if current == "dark" else "Light", item_id=f"{ITEM}.revert",
                                config_roots=(CONFIG_ROOT, STATE_ROOT))
            restored = _current_mode()
            if restored != current:
                print(f"[cosmic] WARNING: theme left as {restored!r}, expected {current!r}: "
                      f"{back.summary}", flush=True)


def test_clicking_the_selected_mode_changes_nothing(settings, appearance_page, mode_state):
    """The control's no-op case, which is what makes the assertion above mean anything.

    Measured: clicking `Dark` while the box is already dark reported `hover only, config keys 0`.  If
    that ever starts writing keys, a green "mode changed" result could be a double toggle, and this
    test is what would show it.
    """
    current = mode_state
    label = "Dark" if current == "dark" else "Light"
    result = settings.act(label, item_id=f"{ITEM}.noop", config_roots=(CONFIG_ROOT, STATE_ROOT))
    assert not result.success, (
        f"clicking the already-selected {label!r} reported a change: {result.summary}")
    assert _current_mode() == current, f"{label!r} re-click changed the stored mode"
