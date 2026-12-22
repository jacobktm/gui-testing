"""Checklist item 26: changing power mode takes effect and is reflected by the top panel applet.

    Changing power mode takes effect and is reflected by top panel applet.

The half this test can witness is "takes effect": `system76-power profile` is the daemon's own answer,
and it is the witness that survived every re-run in the side project.  Measured, the control writes
**no config key** - the state lives in the daemon - so a config diff alone would report "nothing
happened" for a control that worked.

The applet half is recorded, not asserted: the panel's power applet is an icon, and OCR reads the
panel band as `Workspaces Applications Dec 22, 11:19AM` with no profile word in it.  The band is
saved as evidence with `applet_half_witnessed: false` so the coverage document can say this item is
partly covered instead of pretending otherwise.

Radio-group note, measured in runs/ctl2: clicking *High performance* repaints the *Balanced* ring
(416 px), because the previously selected option is what visibly changes.  `group=` exists so that
repaint is attributed to the right control rather than read as a missed click.

Witness scoping, measured on 10.17.91.235 (26.04, 2026-12-22): the first version of this test compared
the whole `system76-power profile` answer and failed its revert assertion, because a profile change on
that machine also moved the backlight (`amdgpu_bl1` 100% -> 37%) while `Power Profile: Balanced` came
back correctly.  The profile claim and the brightness claim are different checklist items, so the
witness asks for the profile line and the backlight is recorded next to it.
"""
from __future__ import annotations

import pytest

from harness.cosmic.state import run_witness

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "power.mode_applies_and_shows_in_applet"
#: `system76-power profile` prints the profile *and* the backlight levels, and a profile change on
#: System76 firmware moves the backlight with it - measured on 26.04, where the revert restored
#: `Power Profile: Balanced` but left `amdgpu_bl1: 24542/65535 = 37%` after a before-state of 100%.
#: Comparing the whole answer conflates the two checklist items, so the witness asks for the profile
#: line alone.  The brightness half is covered by system76-power's own brightness items.
PROFILE = "system76-power profile | sed -n 's/^Power Profile: //p'"
BRIGHTNESS = "system76-power profile | grep -E 'Backlight' | head -1"


def test_power_mode_change_is_witnessed_by_the_daemon(settings):
    nav = settings.go_to_page("power", item_id=ITEM)
    assert nav.success, f"could not reach Power & battery: {nav.summary}"

    original = run_witness(PROFILE)["answer"]
    assert original, f"witness {PROFILE!r} returned nothing - is system76-power installed?"
    backlight = run_witness(BRIGHTNESS)["answer"]

    result = settings.act("High performance", item_id=ITEM, witnesses=[PROFILE],
                          group=["Balanced", "Battery life"], revert="Balanced")
    moved = result.data["witness_changes"]["moved"]
    assert result.success, result.summary
    assert moved, f"no witness moved after clicking High performance: {result.data}"
    assert moved[0]["before"] == original
    assert moved[0]["after"] != original, (
        f"profile read {original!r} before and after: {moved[0]}")

    # The applet half: recorded as a frame and its text, asserted on nothing.
    band = settings.panel_band(item_id=ITEM)
    assert band.get("text") is not None, band
    result.data["panel_band"] = band
    # And what the profile change did to the backlight, recorded rather than asserted - it is the
    # brightness items' claim, not this one's, but a run should be able to see the two effects apart.
    result.data["backlight_before"] = backlight
    result.data["backlight_after"] = run_witness(BRIGHTNESS)["answer"]

    restored = run_witness(PROFILE)["answer"]
    assert restored == original, (
        f"revert to Balanced did not restore the profile: {restored!r} != {original!r}")


def test_the_power_page_offers_the_three_profiles(settings):
    """The control group has to be enumerable before a per-control assertion means anything.

    Item 26's wording is one change, but the same page is what the power-profile coverage in
    system76-power's GUI suite depends on too, and a page that OCRs as noise makes any per-control
    claim unfalsifiable.  This test still reverts what it clicks: a test that changes the profile and
    leaves it changed would make the next test's `original` value meaningless.
    """
    nav = settings.go_to_page("power", item_id=f"{ITEM}.enumerate")
    assert nav.success, nav.summary
    original = run_witness(PROFILE)["answer"]
    content = settings.content_words(item_id=f"{ITEM}.enumerate")
    text = content.get("text", "")
    assert "erformance" in text or "alanced" in text, (
        f"power page unreadable: {text[:200]!r}")
    result = settings.act("High performance", item_id=f"{ITEM}.enumerate",
                          witnesses=[PROFILE], revert="Balanced")
    assert not result.data.get("hover_only"), (
        "the profile row behaved like a heading: hover only, no state")
    assert run_witness(PROFILE)["answer"] == original, (
        "the revert did not leave the profile as this test found it")


@pytest.mark.parametrize("profile", ["Balanced"])
def test_the_profile_witness_works_without_touching_the_ui(settings, profile):
    """A guard on the witness itself: if the command is broken, every power item is unverifiable."""
    record = run_witness(PROFILE)
    assert record["returncode"] == 0, record
    assert record["answer"], record
